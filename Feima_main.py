#!/usr/bin/env python3
"""Feima main: GUI and command-line profiles for the F_K12 keypad."""
import argparse
import copy
from contextlib import contextmanager, ExitStack
from datetime import datetime
import fcntl
import json
import math
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import sys
import time
import uuid
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, colorchooser

from feima_usb import (Device as TransportDevice, KEY_LAYOUT, ENCODERS, ALLOWED_SLOTS,
                       KEYS, MEDIA, RGB_EFFECTS, RGB_COLOR_EFFECTS, RGB_BRIGHTNESS_EFFECTS,
                       color_to_hsv, decode_rgb_block, validate_entry, label)

CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home()/'.config'))) / 'cyber-feima'
AUTOSAVE = CONFIG / 'pripremljene_dodele.json'
# Feima menu palette; state colors stay distinct and device RGB is unchanged.
BG, PANEL, FG, MUTED = '#000000', '#28272A', '#F1ECE7', '#A9A0A7'
ACCENT, GOLD, CYAN = '#713C64', '#F6A62A', '#43B7C4'
GOOD, DIRTY = '#23463C', '#65401C'
LOADED, LOADED_FG = CYAN, '#101719'
VERSION = '0.8'
MENU_SLOT = 15  # Right encoder click, with the encoders at the bottom.
MENU_ENTRY = {'kind': 'key', 'key': 'F12', 'mods': 3}  # Ctrl+Shift+F12


class Device(TransportDevice):
    """One writer at a time across this version's GUI and CLI processes."""
    def __enter__(self):
        CONFIG.mkdir(parents=True, exist_ok=True)
        self._usb_lock = (CONFIG / 'usb.lock').open('a')
        try:
            fcntl.flock(self._usb_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._usb_lock.close()
            self._usb_lock = None
            raise RuntimeError('Drugi Feima main prenos je u toku. Sačekaj njegov završetak.') from None
        try:
            return super().__enter__()
        except BaseException:
            self.release_lock()
            raise

    def release_lock(self):
        lock = getattr(self, '_usb_lock', None)
        if lock is not None:
            self._usb_lock = None
            lock.close()

    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.release_lock()


def request_usb_permission(log):
    """Run only the permission helper in a terminal; keep the GUI unprivileged."""
    script = Path(__file__).resolve().with_name('dozvole_usb.sh')
    if not script.is_file():
        raise RuntimeError('Nedostaje dozvole_usb.sh u folderu programa.')
    terminal = shutil.which('konsole')
    if terminal is None:
        raise RuntimeError('Konsole nije pronađen. Pokreni ručno: bash dozvole_usb.sh')
    log('Nema USB dozvole. Otvaram terminal za dodelu dozvole; unesi sudo lozinku ako je zatražena.')
    result = subprocess.run(
        [terminal, '--separate', '--nofork', '-e', 'bash', str(script), '--automatski'],
        stdin=subprocess.DEVNULL, check=False)
    if result.returncode != 0:
        raise RuntimeError('Dodela USB dozvole nije završena uspešno ili je terminal zatvoren. Pokušaj ponovo.')
    log('Terminal za dozvole je završen. Ponovo proveravam USB pristup.')


@contextmanager
def gui_device(log):
    # Retry opening only: never replay key writes after a transfer has started.
    with ExitStack() as stack:
        try:
            device = stack.enter_context(Device(log))
        except PermissionError:
            request_usb_permission(log)
            try:
                device = stack.enter_context(Device(log))
            except PermissionError:
                raise RuntimeError('USB dozvola i dalje nedostaje. Prenos nije pokrenut; proveri izlaz skripte dozvole_usb.sh.') from None
        yield device


def validate_rgb(rgb):
    if rgb is None:
        return None
    if not isinstance(rgb, dict) or set(rgb) - {'effect', 'brightness', 'color'}:
        raise ValueError('Neispravna LED podešavanja profila.')
    effect = rgb.get('effect')
    if type(effect) is not int or not 0 <= effect < len(RGB_EFFECTS):
        raise ValueError('Nepoznat LED efekat profila.')
    result = {'effect': effect}
    if 'brightness' in rgb:
        value = rgb['brightness']
        if effect not in RGB_BRIGHTNESS_EFFECTS or type(value) is not int or not 1 <= value <= 5:
            raise ValueError('Jačina LED profila nije podržana (očekivano 1–5).')
        result['brightness'] = value
    if 'color' in rgb:
        if effect not in RGB_COLOR_EFFECTS:
            raise ValueError('Izabrani LED efekat ne podržava fiksnu boju.')
        color_to_hsv(rgb['color'])
        result['color'] = rgb['color'].upper()
    return result


def profile_payload(entries, rgb=None):
    result = {'format': 'cyber-feima', 'version': 1, 'model': 'F_K12',
              'entries': {str(k): validate_entry(v) for k, v in entries.items()}}
    rgb = validate_rgb(rgb)
    if rgb is not None:
        result['rgb'] = rgb
    return result


def parse_profile(data):
    if not isinstance(data, dict) or data.get('format') != 'cyber-feima' or data.get('version') != 1 or data.get('model') != 'F_K12':
        raise ValueError('Ovo nije Feima main F_K12 profil verzije 1.')
    validate_rgb(data.get('rgb'))
    entries = data.get('entries')
    if not isinstance(entries, dict) or len(entries) > len(ALLOWED_SLOTS):
        raise ValueError('Neispravna lista dodela.')
    result = {}
    for k, v in entries.items():
        if not isinstance(k, str) or not k.isdecimal() or int(k) not in ALLOWED_SLOTS:
            raise ValueError('Nepodržana pozicija u profilu.')
        slot = int(k)
        if slot in result:
            raise ValueError('Duplirana pozicija u profilu.')
        result[slot] = validate_entry(v)
    return result


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    try:
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_write_state():
    path = CONFIG / 'poslednji_upis.json'
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding='utf-8'))
    entries = parse_profile(data)
    if not isinstance(data.get('revision'), str) or type(data.get('in_progress')) is not bool:
        raise ValueError('Neispravan zapis poslednjeg upisa.')
    return data, entries


class WriteJournal:
    """Known acknowledged assignments, never claimed to be a device readback."""
    def __init__(self, jobs, source):
        previous = read_write_state()
        self.entries = previous[1] if previous else {}
        self.rgb = previous[0].get('rgb') if previous else None
        self.phase = 'keys'
        # Invalidate every targeted slot BEFORE USB writes. A crash cannot leave
        # an old value falsely labelled as the latest acknowledged assignment.
        for slot, _ in jobs:
            self.entries.pop(slot, None)
        self.source = source
        self.total = len(jobs)
        self.written = 0
        self.save(in_progress=True)

    def save(self, in_progress=False, failed=False):
        payload = profile_payload(self.entries, self.rgb)
        payload.update(revision=uuid.uuid4().hex, in_progress=in_progress,
                       failed=failed, source=self.source,
                       updated_at=datetime.now().isoformat(timespec='seconds'),
                       written=self.written, total=self.total, phase=self.phase)
        save_json(CONFIG / 'poslednji_upis.json', payload)

    def confirm(self, slot, entry):
        self.entries[slot] = copy.deepcopy(entry)
        self.written += 1
        self.save(in_progress=True)


def apply_rgb_descriptor(device, rgb):
    rgb = validate_rgb(rgb)
    effect = rgb['effect']
    result = {'effect': effect}
    if 'brightness' in rgb or 'color' in rgb:
        brightness = rgb.get('brightness')
        if brightness is None:
            brightness = decode_rgb_block(device.read_rgb_settings(effect))['brightness']
        actual = device.configure_rgb(effect, brightness, rgb.get('color'))
        result['brightness'] = actual['brightness']
        if effect in RGB_COLOR_EFFECTS and actual['fixed_color']:
            result['color'] = actual['color']
    else:
        device.set_rgb(effect)
    if device.read_rgb() != effect:
        raise RuntimeError('LED efekat nije potvrđen ponovnim čitanjem. Tasteri su možda već promenjeni.')
    return result


def transfer_entries(device, jobs, source, on_written, rgb=None):
    rgb = validate_rgb(rgb)
    if not jobs and rgb is None:
        return
    journal = WriteJournal(jobs, source)
    try:
        for slot, entry in jobs:
            device.write(slot, entry)
            # USB acknowledgment precedes state persistence. If persistence
            # fails, stop; the GUI must not invent an unwritten assignment.
            journal.confirm(slot, entry)
            on_written(slot, entry)
        if rgb is not None:
            journal.phase = 'rgb'
            journal.rgb = None
            journal.save(in_progress=True)
            # LED is deliberately the final hardware operation, after all key ACKs.
            journal.rgb = apply_rgb_descriptor(device, rgb)
    except BaseException:
        try:
            journal.save(failed=True)
        except OSError:
            pass
        raise
    else:
        journal.save()


class App(tk.Tk):
    def __init__(self, initial_entries=None, profile_path=None, initial_rgb=None):
        super().__init__()
        self.title(f'Feima main {VERSION} — F_K12')
        self.geometry('1010x820')
        self.minsize(940, 760)
        self.configure(bg=BG)
        self.entries, self.confirmed, self.buttons, self.names = {}, {}, {}, {}
        self.prepared = set()
        self.state_revision = None
        self.next_state_check = 0
        self.state_error_reported = False
        self.selected = None
        self.rgb_window = None
        self.rgb_widgets = []
        self.rgb_choice = tk.StringVar(value=RGB_EFFECTS[3])
        self.rgb_brightness = tk.IntVar(value=3)
        self.rgb_color = tk.StringVar(value='#00CC66')
        self.rgb_use_color = tk.BooleanVar(value=True)
        self.profile_rgb_enabled = tk.BooleanVar(value=False)
        self.rgb_color_controls = []
        self.rgb_note = tk.StringVar(value="RGB još nije očitan iz uređaja.")
        self.busy = False
        self.events = queue.Queue()
        self.modifiers = [tk.BooleanVar() for _ in range(4)]
        self.kind = tk.StringVar(value='key')
        self.key = tk.StringVar(value='F12')
        self.selection_text = tk.StringVar(value='Izaberi taster ili radnju enkodera')
        self.status = tk.StringVar(value='Spreman. Priključi F_K12 i klikni „Proveri USB”.')
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('.', font=('DejaVu Sans', 10), background=PANEL, foreground=FG)
        style.configure('TFrame', background=BG)
        style.configure('TLabel', background=BG)
        style.configure('TLabelframe', background=BG, bordercolor=PANEL)
        style.configure('TLabelframe.Label', background=BG, foreground=GOLD)
        style.configure('TButton', padding=(10, 7), background=PANEL)
        style.map('TButton', background=[('disabled', PANEL), ('active', ACCENT)],
                  foreground=[('disabled', MUTED), ('active', GOLD)],
                  bordercolor=[('focus', CYAN)])
        style.configure('TMenubutton', background=PANEL, foreground=FG, padding=(10, 7))
        style.map('TMenubutton', background=[('disabled', PANEL), ('active', ACCENT)],
                  foreground=[('disabled', MUTED), ('active', GOLD)])
        style.configure('Vertical.TScrollbar', background=PANEL, troughcolor=BG,
                        arrowcolor=GOLD, bordercolor=BG, lightcolor=PANEL, darkcolor=PANEL)
        style.map('Vertical.TScrollbar', background=[('active', ACCENT)])
        for name in ('TCheckbutton', 'TRadiobutton'):
            style.map(name, background=[('active', BG)],
                      foreground=[('disabled', MUTED), ('active', GOLD)],
                      indicatorbackground=[('selected', CYAN), ('!selected', PANEL)])
        style.configure('TCheckbutton', background=BG)
        style.configure('TRadiobutton', background=BG)
        style.configure('TCombobox', fieldbackground=PANEL, foreground=FG)
        style.map('TCombobox', fieldbackground=[('readonly', PANEL)],
                  foreground=[('disabled', MUTED), ('readonly', FG)],
                  selectbackground=[('readonly', ACCENT)], selectforeground=[('readonly', FG)])
        self.option_add('*TCombobox*Listbox.background', PANEL)
        self.option_add('*TCombobox*Listbox.foreground', FG)
        self.option_add('*TCombobox*Listbox.selectBackground', ACCENT)
        self.option_add('*TCombobox*Listbox.selectForeground', GOLD)
        # Tk file dialogs mix themed entries and classic Tk controls.
        # Give both types an explicit background, foreground and selection pair.
        style.configure('TEntry', fieldbackground=PANEL, foreground=FG,
                        insertcolor=FG, selectbackground=ACCENT, selectforeground=FG)
        style.map('TEntry', foreground=[('disabled', MUTED), ('!disabled', FG)],
                  fieldbackground=[('disabled', BG), ('!disabled', PANEL)])
        for option, value in (('foreground', '#161b22'), ('background', '#ffffff'),
                              ('insertBackground', '#161b22'),
                              ('selectBackground', ACCENT), ('selectForeground', '#ffffff')):
            self.option_add('*Entry.' + option, value)
        self.build()
        if initial_entries is None:
            self.load_initial()
        else:
            self.entries = copy.deepcopy(initial_entries)
            self.load_rgb_descriptor(initial_rgb)
            self.refresh()
            self.status.set(f'Profil {Path(profile_path).name} je učitan u editor. Uređaj nije menjan.')
            self.log('Profil: ' + str(profile_path))
        self.sync_write_state(merge=initial_entries is None)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.after(100, self.poll)

    def build(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=4)
        self.rowconfigure(3, weight=1, minsize=100)
        top = ttk.Frame(self, padding=(18, 12))
        top.grid(row=0, column=0, sticky='ew')
        ttk.Label(top, text='Feima main', foreground=GOLD, font=('DejaVu Sans', 20, 'bold')).pack(side='left')
        ttk.Label(top, text=VERSION + '  ·  F_K12', foreground=MUTED).pack(side='left', padx=16)
        self.connect_btn = ttk.Button(top, text='Proveri USB', command=self.check_usb)
        self.connect_btn.pack(side='right')
        self.rgb_btn = ttk.Button(top, text='RGB osvetljenje…', command=self.open_rgb)
        self.rgb_btn.pack(side='right', padx=8)
        self.sync_btn = ttk.Button(top, text='Osveži prikaz', command=lambda: self.sync_write_state(force=True))
        self.sync_btn.pack(side='right')
        ttk.Label(self, textvariable=self.status, wraplength=940,
                  foreground=CYAN).grid(row=1, column=0, sticky='ew', padx=20, pady=(0, 8))
        viewport = ttk.Frame(self)
        viewport.grid(row=2, column=0, sticky='nsew')
        viewport.columnconfigure(0, weight=1)
        viewport.rowconfigure(0, weight=1)
        canvas = tk.Canvas(viewport, bg=BG, highlightthickness=0, height=600)
        canvas.grid(row=0, column=0, sticky='nsew')
        scrollbar = ttk.Scrollbar(viewport, orient='vertical', command=canvas.yview)
        scrollbar.grid(row=0, column=1, sticky='ns')
        canvas.configure(yscrollcommand=scrollbar.set)
        main = ttk.Frame(canvas, padding=(18, 0))
        item = canvas.create_window(0, 0, window=main, anchor='nw')
        main.bind('<Configure>', lambda _: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda event: canvas.itemconfigure(item, width=event.width))
        def wheel(event):
            if str(event.widget).startswith(str(main)) and event.widget.winfo_class() != 'TCombobox':
                delta = -1 if getattr(event, 'num', None) == 4 or getattr(event, 'delta', 0) > 0 else 1
                canvas.yview_scroll(delta, 'units')
        self.bind_all('<Button-4>', wheel, add='+')
        self.bind_all('<Button-5>', wheel, add='+')
        self.bind_all('<MouseWheel>', wheel, add='+')
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=1)
        pad = ttk.LabelFrame(main, text='Tastatura — enkoderi dole', padding=12)
        pad.grid(row=0, column=0, sticky='nsew', padx=(0, 14))
        for col in range(3):
            pad.columnconfigure(col, weight=1)
        number = 0
        for row, slots in enumerate(KEY_LAYOUT):
            for col, slot in enumerate(slots):
                number += 1
                self.names[slot] = f'Taster {number} — red {row+1}, kolona {col+1}'
                btn = tk.Button(pad, text=f'{number}\nNedodeljeno', height=2,
                                width=12, wraplength=125, bg=PANEL, fg=FG,
                                activebackground=ACCENT, activeforeground=GOLD,
                                relief='flat', bd=2, highlightthickness=2,
                                highlightbackground=PANEL,
                                command=lambda s=slot: self.select_slot(s))
                btn.grid(row=row, column=col, sticky='nsew', padx=4, pady=4)
                self.buttons[slot] = (btn, str(number))
        enc = ttk.Frame(pad)
        enc.grid(row=4, column=0, columnspan=3, sticky='ew', pady=(14, 0))
        for col, (name, slots) in enumerate(ENCODERS.items()):
            box = ttk.LabelFrame(enc, text=name + ' · probno', padding=6)
            box.grid(row=0, column=col, sticky='nsew', padx=4)
            enc.columnconfigure(col, weight=1)
            for r, (action, slot) in enumerate(zip(('Ulevo ↶', 'Klik', 'Udesno ↷'), slots)):
                self.names[slot] = f'{name}: {action}'
                btn = tk.Button(box, text=action + '\nNedodeljeno', width=20,
                                bg=PANEL, fg=FG, activebackground=ACCENT,
                                activeforeground=GOLD, relief='flat', bd=2,
                                highlightthickness=2, highlightbackground=PANEL,
                                command=lambda s=slot: self.select_slot(s))
                btn.grid(row=r, column=0, sticky='ew', pady=3)
                box.columnconfigure(0, weight=1)
                self.buttons[slot] = (btn, action)
        editor = ttk.LabelFrame(main, text='Dodela', padding=15)
        editor.grid(row=0, column=1, sticky='nsew')
        editor.columnconfigure(0, weight=1)
        ttk.Label(editor, textvariable=self.selection_text, wraplength=390,
                  font=('DejaVu Sans', 11, 'bold')).grid(row=0, column=0, sticky='w', pady=(0, 18))
        types = ttk.Frame(editor)
        types.grid(row=1, column=0, sticky='w')
        ttk.Radiobutton(types, text='Taster / kombinacija', variable=self.kind,
                        value='key', command=self.update_kind).pack(anchor='w')
        ttk.Radiobutton(types, text='Multimedija', variable=self.kind, value='media',
                        command=self.update_kind).pack(anchor='w', pady=(6, 12))
        self.combo = ttk.Combobox(editor, textvariable=self.key, values=list(KEYS), state='readonly')
        self.combo.grid(row=2, column=0, sticky='ew', pady=4)
        mods = ttk.Frame(editor)
        mods.grid(row=3, column=0, sticky='w', pady=(10, 14))
        self.checks = []
        for name, value in zip(('Ctrl', 'Shift', 'Alt', 'Meta'), self.modifiers):
            cb = ttk.Checkbutton(mods, text=name, variable=value)
            cb.pack(side='left', padx=(0, 8))
            self.checks.append(cb)
        ttk.Button(editor, text='Pripremi dodelu', command=self.prepare).grid(row=4, column=0, sticky='ew', pady=5)
        self.write_one = ttk.Button(editor, text='Upiši izabranu stavku u tastaturu', command=self.write_selected)
        self.write_one.grid(row=5, column=0, sticky='ew', pady=5)
        self.write_pending = ttk.Button(editor, text='Upiši sve pripremljene stavke', command=self.write_all)
        self.write_pending.grid(row=6, column=0, sticky='ew', pady=5)
        ttk.Label(editor, text='Prikaz ne čita mapu iz tastature.',
                  foreground=MUTED, wraplength=390).grid(row=8, column=0, sticky='w', pady=(0, 12))
        profiles = ttk.Frame(editor)
        profiles.grid(row=9, column=0, sticky='ew')
        self.save_profile_btn = ttk.Menubutton(profiles, text='Sačuvaj profil ▾')
        save_menu = tk.Menu(self.save_profile_btn, tearoff=False, bg=PANEL, fg=FG,
                            activebackground=ACCENT, activeforeground=GOLD)
        save_menu.add_command(label='Sve lokalne dodele…', command=self.export_profile)
        save_menu.add_command(label='Samo pripremljene stavke…',
                              command=lambda: self.export_profile(prepared_only=True))
        self.save_profile_btn.configure(menu=save_menu)
        self.save_profile_btn.pack(side='left', padx=(0, 6))
        self.import_btn = ttk.Button(profiles, text='Učitaj profil…', command=self.import_profile)
        self.import_btn.pack(side='left')
        ttk.Label(editor, text='Učitavanje profila daje tirkizne stavke. '
                  'Za ceo profil prvo klikni „Pripremi ceo profil”.', foreground=MUTED,
                  wraplength=390).grid(row=10, column=0, sticky='w', pady=10)
        self.prepare_all_btn = ttk.Button(editor, text='Pripremi ceo profil', command=self.prepare_all)
        self.prepare_all_btn.grid(row=11, column=0, sticky='ew', pady=(0, 4))
        ttk.Checkbutton(editor, text='LED uz profil (podešavanja u RGB…)',
                        variable=self.profile_rgb_enabled, command=self.remember).grid(
                            row=12, column=0, sticky='w', pady=(2, 4))
        bottom = ttk.Frame(self, padding=(18, 12))
        bottom.grid(row=3, column=0, sticky='nsew')
        bottom.columnconfigure(0, weight=1)
        bottom.rowconfigure(1, weight=1)
        ttk.Label(bottom, text='Zapis komunikacije').grid(row=0, column=0, sticky='w')
        self.logbox = tk.Text(bottom, height=6, bg=PANEL, fg=FG, insertbackground=FG, selectbackground=ACCENT, selectforeground=FG,
                              font=('DejaVu Sans Mono', 9), wrap='word', state='disabled')
        self.logbox.grid(row=1, column=0, sticky='nsew', pady=(5, 0))
        scroll = ttk.Scrollbar(bottom, command=self.logbox.yview)
        scroll.grid(row=1, column=1, sticky='ns', pady=(5, 0))
        self.logbox.configure(yscrollcommand=scroll.set)

    def log(self, text):
        self.logbox.configure(state='normal')
        self.logbox.insert('end', text + '\n')
        self.logbox.see('end')
        self.logbox.configure(state='disabled')

    def load_initial(self):
        try:
            if AUTOSAVE.exists():
                data = json.loads(AUTOSAVE.read_text(encoding='utf-8'))
                self.entries = parse_profile(data)
                self.load_rgb_descriptor(data.get('rgb'))
                marked = data.get('prepared_slots', [])
                if isinstance(marked, list):
                    self.prepared = {s for s in marked if type(s) is int and s in self.entries}
                self.log('Učitane lokalne dodele. Ništa nije automatski upisano u uređaj.')
        except (OSError, ValueError) as error:
            self.log('Lokalni profil nije učitan: ' + str(error))
        self.refresh()

    def remember(self):
        try:
            payload = profile_payload(self.entries, self.profile_rgb_descriptor())
            payload['prepared_slots'] = sorted(self.prepared)
            save_json(AUTOSAVE, payload)
        except OSError as error:
            self.log('Ne mogu sačuvati lokalni plan: ' + str(error))
        except (ValueError, tk.TclError) as error:
            self.log('Lokalni plan nije sačuvan — proveri LED podešavanja: ' + str(error))

    def load_rgb_descriptor(self, rgb):
        rgb = validate_rgb(rgb)
        self.profile_rgb_enabled.set(rgb is not None)
        if rgb is not None:
            self.rgb_choice.set(RGB_EFFECTS[rgb['effect']])
            if 'brightness' in rgb:
                self.rgb_brightness.set(rgb['brightness'])
            self.rgb_use_color.set('color' in rgb)
            if 'color' in rgb:
                self.rgb_color.set(rgb['color'])
            self.rgb_note.set('LED podešavanja učitana iz profila; još nisu poslata u tastaturu.')
            self.update_swatch()
            self.update_rgb_controls()

    def profile_rgb_descriptor(self):
        if not self.profile_rgb_enabled.get():
            return None
        effect = RGB_EFFECTS.index(self.rgb_choice.get())
        rgb = {'effect': effect}
        if effect in RGB_BRIGHTNESS_EFFECTS:
            rgb['brightness'] = self.rgb_brightness.get()
        if effect in RGB_COLOR_EFFECTS and self.rgb_use_color.get():
            rgb['color'] = self.rgb_color.get()
        return validate_rgb(rgb)

    def select_slot(self, slot):
        if self.busy:
            return
        self.selected = slot
        self.selection_text.set(self.names[slot])
        entry = self.entries.get(slot, {'kind': 'key', 'key': 'F12', 'mods': 0})
        self.kind.set(entry['kind'])
        self.update_kind()
        self.key.set(entry['key'])
        for bit, variable in zip((1, 2, 4, 8), self.modifiers):
            variable.set(bool(entry['mods'] & bit))
        self.refresh()

    def update_kind(self):
        media = self.kind.get() == 'media'
        values = list(MEDIA if media else KEYS)
        self.combo.configure(values=values)
        if self.key.get() not in values:
            self.key.set(values[0])
        for checkbox, variable in zip(self.checks, self.modifiers):
            checkbox.configure(state='disabled' if media else 'normal')
            if media:
                variable.set(False)

    def edited_entry(self):
        return validate_entry({'kind': self.kind.get(), 'key': self.key.get(),
                               'mods': sum(bit for bit, v in zip((1, 2, 4, 8), self.modifiers) if v.get())})

    def prepare(self):
        if self.busy:
            return
        if self.selected is None:
            messagebox.showinfo('Izbor', 'Prvo izaberi taster ili radnju enkodera.')
            return
        try:
            entry = self.edited_entry()
        except ValueError as error:
            messagebox.showerror('Dodela', str(error))
            return
        self.entries[self.selected] = entry
        self.prepared.add(self.selected)
        self.remember()
        self.status.set('Pripremljeno: ' + self.names[self.selected] + ' → ' + label(entry))
        self.refresh()

    def prepare_all(self):
        if self.busy:
            return
        self.prepared.update(self.entries)
        self.remember()
        self.status.set(f'Pripremljeno {len(self.prepared)} stavki. Još ništa nije upisano.')
        self.refresh()

    def sync_write_state(self, merge=True, force=False):
        if self.busy:
            return
        try:
            result = read_write_state()
        except (OSError, ValueError) as error:
            if not self.state_error_reported:
                self.log('Zapis poslednjeg upisa nije učitan: ' + str(error))
                self.state_error_reported = True
            return
        self.state_error_reported = False
        if result is None:
            return
        state, known = result
        if state['revision'] == self.state_revision and not force:
            return
        self.state_revision = state['revision']
        self.confirmed = known
        # Preserve unprepared typing in the editor as well as staged assignments.
        editing = False
        if self.selected is not None:
            try:
                editing = self.edited_entry() != self.entries.get(self.selected)
            except ValueError:
                editing = True
        changed = False
        if merge and not state['in_progress']:
            for slot, entry in known.items():
                if slot not in self.prepared and not (editing and slot == self.selected):
                    if self.entries.get(slot) != entry:
                        self.entries[slot] = copy.deepcopy(entry)
                        changed = True
            if changed:
                self.remember()
                if self.selected is not None and not editing:
                    self.select_slot(self.selected)
        if state['in_progress']:
            text = f"USB upis u toku: {state.get('written', 0)}/{state.get('total', '?')}."
        else:
            source = Path(str(state.get('source', ''))).name
            text = ('Prenos prekinut; zeleno označava samo poznate potvrđene dodele. '
                    if state.get('failed') else 'Poslednji potvrđeni upis: ' + source + '. ')
            text += 'Ovo je zapis programa, ne očitavanje mape iz tastature.'
            if self.prepared:
                text += f' Sačuvano {len(self.prepared)} pripremljenih stavki.'
        self.status.set(text)
        self.refresh()

    def refresh(self):
        for slot, (button, title) in self.buttons.items():
            entry = self.entries.get(slot)
            color = (PANEL if entry is None else DIRTY if slot in self.prepared else
                     GOOD if self.confirmed.get(slot) == entry else LOADED)
            button.configure(text=title+'\n'+label(entry), bg=color,
                             fg=LOADED_FG if color == LOADED else FG,
                             highlightbackground=CYAN if slot == self.selected else color)
        for button in (self.connect_btn, self.write_one, self.write_pending, self.import_btn, self.save_profile_btn,
                       self.rgb_btn, self.sync_btn, self.prepare_all_btn):
            button.configure(state='disabled' if self.busy else 'normal')
        for widget in self.rgb_widgets:
            if widget.winfo_exists():
                widget.configure(state='disabled' if self.busy else 'normal')
        if self.rgb_window is not None and self.rgb_window.winfo_exists():
            self.update_rgb_controls()

    def check_usb(self):
        self.start_job([])

    def write_selected(self):
        if self.busy:
            return
        if self.selected is None:
            messagebox.showinfo('Izbor', 'Prvo izaberi taster ili radnju enkodera.')
            return
        try:
            entry = self.edited_entry()
        except ValueError as error:
            messagebox.showerror('Dodela', str(error))
            return
        self.entries[self.selected] = entry
        self.remember()
        self.start_job([(self.selected, copy.deepcopy(entry))])

    def write_all(self):
        if self.busy:
            return
        pending = [(slot, copy.deepcopy(entry)) for slot, entry in sorted(self.entries.items())
                   if slot in self.prepared]
        try:
            rgb = self.profile_rgb_descriptor()
        except (ValueError, tk.TclError) as error:
            messagebox.showerror('LED profila', str(error), parent=self)
            return
        if not pending and rgb is None:
            messagebox.showinfo('Dodele', 'Nema pripremljenih stavki za upis.')
            return
        self.start_job(pending, rgb=('profile', rgb) if rgb is not None else None)

    def start_job(self, jobs, rgb=None):
        if self.busy:
            return
        self.busy = True
        self.status.set('RGB komunikacija…' if rgb else 'Proveravam USB…' if not jobs else f'Upisujem {len(jobs)} stavki…')
        for slot, _ in jobs:
            self.confirmed.pop(slot, None)
        self.refresh()
        def work():
            records = []
            def record(text):
                records.append(text)
                self.events.put(('log', text))
            try:
                with gui_device(record) as device:
                    transfer_entries(device, jobs, 'GUI',
                                     lambda slot, entry: self.events.put(('written', slot, entry)),
                                     rgb=rgb[1] if rgb and rgb[0] == 'profile' else None)
                    if rgb is not None and rgb[0] != 'profile':
                        if rgb[0] == 'read':
                            effect = device.read_rgb()
                            state = decode_rgb_block(device.read_rgb_settings(effect)) if effect in RGB_BRIGHTNESS_EFFECTS else None
                            self.events.put(('rgb_state', 'read', effect, state))
                        elif rgb[0] == 'configure':
                            state = device.configure_rgb(rgb[1], rgb[2], rgb[3])
                            self.events.put(('rgb_state', 'configure', rgb[1], state))
                        else:
                            device.set_rgb(rgb[1])
                            self.events.put(('rgb_done', 'write', rgb[1]))
                if rgb is None or rgb[0] == 'profile':
                    self.events.put(('done', len(jobs)))
            except Exception as error:
                if isinstance(error, PermissionError):
                    message = 'Nema USB dozvole. U terminalu pokreni: bash dozvole_usb.sh'
                else:
                    message = str(error)
                record('PREKID: ' + message)
                self.events.put(('error', message))
            finally:
                try:
                    folder = CONFIG / 'logs'
                    name = datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.log'
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder/name).write_text('\n'.join(records)+'\n', encoding='utf-8')
                except OSError as error:
                    self.events.put(('log', 'Zapis na disk nije sačuvan: '+str(error)))
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == 'log':
                    self.log(event[1])
                elif event[0] == 'written':
                    self.confirmed[event[1]] = event[2]
                    self.prepared.discard(event[1])
                    self.remember()
                    self.refresh()
                elif event[0] == 'done':
                    self.busy = False
                    self.status.set('USB komunikacija radi — model F_K12.' if event[1] == 0 else
                                    f'Uređaj potvrdio {event[1]} upisa. Proveri dejstvo fizičkim tasterima.')
                    self.refresh()
                elif event[0] == 'rgb_state':
                    self.busy = False
                    self.rgb_choice.set(RGB_EFFECTS[event[2]])
                    if event[3] is not None:
                        self.rgb_brightness.set(event[3]['brightness'])
                        self.rgb_color.set(event[3]['color'])
                        self.rgb_use_color.set(event[3]['fixed_color'])
                        self.update_swatch()
                    self.update_rgb_controls()
                    text = ('Očitano: ' if event[1] == 'read' else 'Parametri upisani i očitani; proveri svetla: ') + RGB_EFFECTS[event[2]]
                    self.rgb_note.set(text)
                    self.status.set(text)
                    self.refresh()
                elif event[0] == 'rgb_done':
                    self.busy = False
                    self.rgb_choice.set(RGB_EFFECTS[event[2]])
                    self.update_rgb_controls()
                    text = ('Očitano: ' if event[1] == 'read' else 'Komanda potvrđena; proveri svetla: ') + RGB_EFFECTS[event[2]]
                    self.rgb_note.set(text)
                    self.status.set(text)
                    self.refresh()
                elif event[0] == 'error':
                    self.busy = False
                    self.status.set('Prekinuto: '+event[1])
                    self.refresh()
                    messagebox.showerror('USB komunikacija', event[1])
        except queue.Empty:
            pass
        if time.monotonic() >= self.next_state_check:
            self.next_state_check = time.monotonic() + 1
            self.sync_write_state()
        self.after(100, self.poll)

    def open_rgb(self):
        if self.rgb_window is not None and self.rgb_window.winfo_exists():
            self.rgb_window.lift()
            return
        window = tk.Toplevel(self)
        self.rgb_window = window
        window.title('Feima main — boja i jačina ' + VERSION)
        window.configure(bg=BG)
        window.resizable(False, False)
        content = ttk.Frame(window, padding=20)
        content.pack(fill='both', expand=True)
        ttk.Label(content, text='RGB osvetljenje', foreground=GOLD, font=('DejaVu Sans', 16, 'bold')).pack(anchor='w')
        ttk.Label(content, text='Efekat, boja i pet nivoa jačine', foreground=MUTED).pack(anchor='w', pady=(4, 14))
        self.rgb_combo = ttk.Combobox(
            content,
            values=tuple(name for name in RGB_EFFECTS if name != 'Muzika'),
            textvariable=self.rgb_choice,
                                     state='readonly', width=42)
        self.rgb_combo.pack(fill='x', pady=4)
        self.rgb_combo.bind('<<ComboboxSelected>>', lambda event: self.update_rgb_controls())
        self.rgb_widgets = []
        buttons = ttk.Frame(content)
        buttons.pack(fill='x', pady=10)
        for title, action in (
                ('Očitaj iz tastature', lambda: self.start_job([], rgb=('read', None))),
                ('Samo promeni efekat', self.apply_rgb),
                ('Ugasi RGB', lambda: self.start_job([], rgb=('write', 6)))):
            button = ttk.Button(buttons, text=title, command=action)
            button.pack(side='left', padx=(0, 6))
            self.rgb_widgets.append(button)
        settings = ttk.LabelFrame(content, text='Boja i jačina izabranog efekta', padding=12)
        settings.pack(fill='x', pady=8)
        self.rgb_scale = tk.Scale(settings, from_=1, to=5, resolution=1,
                                  orient='horizontal', variable=self.rgb_brightness,
                                  label='Jačina svetla: 1–5', bg=BG, fg=FG,
                                  troughcolor=PANEL, highlightthickness=0,
                                  activebackground=ACCENT)
        self.rgb_scale.pack(fill='x', pady=(0, 12))
        self.rgb_color_check = ttk.Checkbutton(settings, text='Primeni izabranu boju',
                                              variable=self.rgb_use_color,
                                              command=self.update_rgb_controls)
        self.rgb_color_check.pack(anchor='w')
        colors = ttk.Frame(settings)
        colors.pack(fill='x', pady=8)
        self.rgb_swatch = tk.Label(colors, width=5, bg=self.rgb_color.get(), relief='sunken')
        self.rgb_swatch.pack(side='left', padx=(0, 8))
        self.rgb_hex_entry = tk.Entry(
            colors, textvariable=self.rgb_color, width=12,
            font=('DejaVu Sans Mono', 11), bg=PANEL, fg=FG,
            insertbackground=FG, selectbackground=ACCENT,
            selectforeground=FG, disabledbackground=BG,
            disabledforeground=MUTED, relief='solid', bd=1,
            highlightthickness=1, highlightbackground=PANEL,
            highlightcolor=CYAN)
        self.rgb_hex_entry.pack(side='left', padx=(0, 8))
        self.rgb_hex_entry.bind('<FocusOut>', lambda event: self.update_swatch())
        self.rgb_pick_btn = ttk.Button(colors, text='Izaberi boju…', command=self.choose_rgb_color)
        self.rgb_pick_btn.pack(side='left')
        self.rgb_apply_settings = ttk.Button(settings, text='Primeni boju i jačinu', command=self.apply_rgb_settings)
        self.rgb_apply_settings.pack(fill='x', pady=(4, 0))
        self.rgb_note_label = ttk.Label(content, textvariable=self.rgb_note, foreground=CYAN, wraplength=560)
        self.rgb_note_label.pack(anchor='w', pady=8)
        ttk.Label(content, text='Boju možeš uneti i kao HEX kod glavne tastature. '
                  'Izabrane vrednosti šalju se tek klikom na Primeni. '
                  'Promena boja podržava jačinu, a Muzika i Ugašeno zadržavaju svoje parametre.',
                  foreground=MUTED, wraplength=560).pack(anchor='w', pady=8)
        self.refresh()

    def update_swatch(self):
        try:
            color_to_hsv(self.rgb_color.get())
        except ValueError:
            return
        if hasattr(self, 'rgb_swatch') and self.rgb_swatch.winfo_exists():
            self.rgb_swatch.configure(bg=self.rgb_color.get())

    def update_rgb_controls(self):
        if self.rgb_window is None or not self.rgb_window.winfo_exists():
            return
        effect = RGB_EFFECTS.index(self.rgb_choice.get())
        brightness = not self.busy and effect in RGB_BRIGHTNESS_EFFECTS
        color = not self.busy and effect in RGB_COLOR_EFFECTS
        self.rgb_combo.configure(state='disabled' if self.busy else 'readonly')
        self.rgb_scale.configure(state='normal' if brightness else 'disabled')
        self.rgb_apply_settings.configure(state='normal' if brightness else 'disabled')
        self.rgb_color_check.configure(state='normal' if color else 'disabled')
        for widget in (self.rgb_hex_entry, self.rgb_pick_btn):
            widget.configure(state='normal' if color and self.rgb_use_color.get() else 'disabled')

    def choose_rgb_color(self):
        try:
            color_to_hsv(self.rgb_color.get())
            initial = self.rgb_color.get()
        except ValueError:
            initial = '#00CC66'
        _, color = colorchooser.askcolor(color=initial, parent=self.rgb_window, title='Boja tastature')
        if color:
            self.rgb_color.set(color.upper())
            self.rgb_use_color.set(True)
            self.update_swatch()
            self.update_rgb_controls()

    def apply_rgb(self):
        if not self.busy:
            self.start_job([], rgb=('write', RGB_EFFECTS.index(self.rgb_choice.get())))

    def apply_rgb_settings(self):
        if self.busy:
            return
        effect = RGB_EFFECTS.index(self.rgb_choice.get())
        if effect not in RGB_BRIGHTNESS_EFFECTS:
            return
        color = self.rgb_color.get() if effect in RGB_COLOR_EFFECTS and self.rgb_use_color.get() else None
        try:
            brightness = self.rgb_brightness.get()
            if color is not None:
                color_to_hsv(color)
        except (ValueError, tk.TclError) as error:
            messagebox.showerror('RGB podešavanja', str(error), parent=self.rgb_window)
            return
        self.update_swatch()
        self.start_job([], rgb=('configure', effect, brightness, color))

    def export_profile(self, prepared_only=False):
        if self.busy:
            return
        # Snapshot before opening the modal dialog: background CLI synchronization
        # must not silently change which assignments this save operation exports.
        entries = {slot: copy.deepcopy(entry) for slot, entry in self.entries.items()
                   if not prepared_only or slot in self.prepared}
        try:
            rgb = self.profile_rgb_descriptor()
        except (ValueError, tk.TclError) as error:
            messagebox.showerror('LED profila', str(error), parent=self)
            return
        if prepared_only and not entries and rgb is None:
            messagebox.showinfo('Profil', 'Nema pripremljenih stavki.\n'
                                'Klikni „Pripremi dodelu” za tastere koje želiš u profilu.\n'
                                'Narandžaste stavke sačuvaj pre njihovog upisa.', parent=self)
            return
        title = 'Sačuvaj samo pripremljene stavke' if prepared_only else 'Sačuvaj sve lokalne dodele'
        path = filedialog.asksaveasfilename(parent=self, title=title,
                                          defaultextension='.json', filetypes=[('Feima main profil', '*.json')])
        if path:
            try:
                save_json(Path(path), profile_payload(entries, rgb))
                self.log(f'Sačuvan profil: {Path(path).name} — {len(entries)} stavki; '
                         f'LED: {"da" if rgb is not None else "ne"}. Tastatura nije menjana.')
            except (OSError, ValueError) as error:
                messagebox.showerror('Profil', str(error))

    def import_profile(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self, filetypes=[('Feima main profil', '*.json')])
        if path:
            try:
                _, entries, rgb = load_profile_document(path)
            except (OSError, ValueError) as error:
                messagebox.showerror('Profil', str(error))
                return
            self.entries = entries
            self.load_rgb_descriptor(rgb)
            self.prepared.clear()
            self.selected = None
            self.selection_text.set('Izaberi taster ili radnju enkodera')
            self.remember()
            self.refresh()
            self.status.set('Profil je učitan u editor. Uređaj nije menjan.')

    def close(self):
        if self.busy:
            messagebox.showinfo('USB komunikacija', 'Sačekaj završetak prenosa pre zatvaranja.')
            return
        self.remember()
        self.destroy()


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Dupliran JSON ključ: ' + key)
        result[key] = value
    return result


def load_profile_document(filename):
    path = Path(filename).expanduser()
    # Prefer an explicitly named path relative to the caller's directory.
    # A bare bundled filename also works when a desktop shortcut starts elsewhere.
    if not path.is_absolute() and len(path.parts) == 1 and not path.exists():
        bundled = Path(__file__).resolve().parent / path
        if bundled.exists():
            path = bundled
    path = path.resolve()
    data = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=no_duplicate_keys)
    return path, parse_profile(data), validate_rgb(data.get('rgb'))


def load_profile_file(filename):
    path, entries, _ = load_profile_document(filename)
    return path, entries


def apply_profile(path, entries, ack_pause=1.0, rgb=None):
    # Revalidate the complete plan before opening USB, never halfway through a write.
    entries = parse_profile(profile_payload(entries))
    rgb = validate_rgb(rgb)
    if not entries and rgb is None:
        print('Profil je prazan. Ništa nije upisano.', file=sys.stderr)
        return 2
    records = CONFIG / 'logs'
    try:
        records.mkdir(parents=True, exist_ok=True)
        logpath = records / (datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '_cli.log')
        logfile = logpath.open('x', encoding='utf-8')
    except OSError as error:
        print('Ne mogu otvoriti zapis komunikacije; ništa nije upisano: ' + str(error), file=sys.stderr)
        return 1
    written = 0
    start = time.monotonic()
    with logfile:
        def record(text):
            logfile.write(text + '\n')
            logfile.flush()
            if not text.startswith(('TX ', 'RX ')):
                print(text, flush=True)
        record(f'Feima main {VERSION} — primena profila: {path}')
        record(f'Stavki: {len(entries)}; pauza posle potvrde: {ack_pause:g} s.')
        if rgb is not None:
            record('LED će se primeniti posle uspešnog upisa svih navedenih tastera.')
        if ack_pause < 1:
            record('PROBNI BRŽI PRENOS: kraća pauza još nije potvrđena na uređaju.')
        record('Ne pritiskaj tastere i ne isključuj tastaturu dok prenos traje.')
        record('Zapis: ' + str(logpath))
        try:
            with Device(record, ack_pause=ack_pause) as device:
                def on_written(slot, entry):
                    nonlocal written
                    written += 1
                    record(f'Potvrđeno {written}/{len(entries)} stavki.')
                transfer_entries(device, sorted(entries.items()), str(path), on_written, rgb=rgb)
        except KeyboardInterrupt:
            record(f'PREKINUTO: potvrđeno {written}/{len(entries)} stavki. '
                   'Poslednja stavka može biti delimično upisana; nema automatskog vraćanja.')
            return 130
        except Exception as error:
            message = ('Nema USB dozvole. Pokreni: bash dozvole_usb.sh' if isinstance(error, PermissionError)
                       else str(error))
            record(f'GREŠKA: {message}')
            record(f'Potvrđeno {written}/{len(entries)} stavki. Prenos je zaustavljen; '
                   'nepotvrđena stavka može biti delimično upisana. Nema automatskog vraćanja.')
            return 1
        record(f'GOTOVO: uređaj potvrdio {written} upisa za {time.monotonic()-start:.1f} s. '
               'Program završava rad. Fizičko dejstvo proveri tasterima.')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=f'Feima main {VERSION}: bez argumenta otvara editor; JSON argument primenjuje profil i izlazi.')
    parser.add_argument('profile', nargs='?', help='Feima main JSON profil')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true', help='Primeni profil i izađi (podrazumevano uz JSON)')
    mode.add_argument('--edit', action='store_true', help='Samo učitaj profil u editor, bez USB upisa')
    mode.add_argument('--dry-run', action='store_true', help='Proveri i prikaži profil, bez prozora i USB pristupa')
    parser.add_argument('--exit', action='store_true', help='Kompatibilni dodatak uz primenu; već se automatski izlazi')
    parser.add_argument('--ack-pause', type=float, default=1.0, metavar='SEKUNDE',
                        help='Probna pauza posle USB potvrde (0.1–2; stabilno podrazumevano: 1)')
    parser.add_argument('--version', action='version', version=VERSION)
    parser.add_argument('--keep-menu-key', action='store_true',
                        help='Ne menjaj pritisak desnog enkodera (za Feima menu)')
    args = parser.parse_args(argv)
    if not math.isfinite(args.ack_pause) or not 0.1 <= args.ack_pause <= 2:
        parser.error('--ack-pause mora biti između 0.1 i 2 sekunde.')
    if not args.profile and (args.apply or args.edit or args.dry_run or args.exit or args.keep_menu_key or args.ack_pause != 1):
        parser.error('Za ovu opciju navedi JSON profil.')
    if args.exit and (args.edit or args.dry_run):
        parser.error('--exit se koristi samo pri primeni profila.')
    if args.edit and args.ack_pause != 1:
        parser.error('--ack-pause važi za komandnu primenu, ne za editor.')
    entries = None
    rgb = None
    path = None
    if args.profile:
        try:
            path, entries, rgb = load_profile_document(args.profile)
            if args.keep_menu_key and MENU_SLOT in entries:
                entries.pop(MENU_SLOT)
                print('Pritisak desnog enkodera ostaje neizmenjen (Ctrl+Shift+F12 za meni).')
            if not entries and rgb is None:
                raise ValueError('Profil nema dodela za primenu.')
        except (OSError, ValueError, RecursionError) as error:
            print('Profil nije učitan; ništa nije upisano: ' + str(error), file=sys.stderr)
            return 2
        if args.dry_run:
            print(f'Profil je ispravan: {path}\nStavki: {len(entries)}. Bez pristupa USB uređaju.')
            for slot, entry in sorted(entries.items()):
                print(f'  {slot:2d}: {label(entry)}')
            if rgb is not None:
                print('LED:', json.dumps(rgb, ensure_ascii=False))
            return 0
        if not args.edit:
            return apply_profile(path, entries, args.ack_pause, rgb=rgb)
    try:
        App(initial_entries=entries, profile_path=path, initial_rgb=rgb).mainloop()
    except tk.TclError as error:
        print('Grafički prozor nije otvoren: ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
