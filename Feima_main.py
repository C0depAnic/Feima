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
                       KEYS, MEDIA, MEDIA_LABELS, MEDIA_CHOICES, RGB_EFFECTS, RGB_COLOR_EFFECTS, RGB_BRIGHTNESS_EFFECTS,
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
            raise RuntimeError('Another Feima transfer is running. Wait for it to finish.') from None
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
        raise RuntimeError('dozvole_usb.sh is missing from the application folder.')
    terminal = shutil.which('konsole')
    if terminal is None:
        raise RuntimeError('Konsole was not found. Run manually: bash dozvole_usb.sh')
    log('USB access denied. Opening the permission helper; enter your sudo password if requested.')
    result = subprocess.run(
        [terminal, '--separate', '--nofork', '-e', 'bash', str(script), '--automatski'],
        stdin=subprocess.DEVNULL, check=False)
    if result.returncode != 0:
        raise RuntimeError('USB access was not granted or the terminal was closed. Please try again.')
    log('Permission helper closed. Checking USB access again.')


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
                raise RuntimeError('USB access is still denied. Transfer not started; check dozvole_usb.sh output.') from None
        yield device


def validate_rgb(rgb):
    if rgb is None:
        return None
    if not isinstance(rgb, dict) or set(rgb) - {'effect', 'brightness', 'color'}:
        raise ValueError('Invalid profile LED settings.')
    effect = rgb.get('effect')
    if type(effect) is not int or not 0 <= effect < len(RGB_EFFECTS):
        raise ValueError('Unknown profile LED effect.')
    result = {'effect': effect}
    if 'brightness' in rgb:
        value = rgb['brightness']
        if effect not in RGB_BRIGHTNESS_EFFECTS or type(value) is not int or not 1 <= value <= 5:
            raise ValueError('Unsupported profile LED brightness (expected 1–5).')
        result['brightness'] = value
    if 'color' in rgb:
        if effect not in RGB_COLOR_EFFECTS:
            raise ValueError('The selected LED effect does not support a fixed color.')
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
        raise ValueError('This is not a version 1 Feima main F_K12 profile.')
    validate_rgb(data.get('rgb'))
    entries = data.get('entries')
    if not isinstance(entries, dict) or len(entries) > len(ALLOWED_SLOTS):
        raise ValueError('Invalid assignment list.')
    result = {}
    for k, v in entries.items():
        if not isinstance(k, str) or not k.isdecimal() or int(k) not in ALLOWED_SLOTS:
            raise ValueError('Unsupported slot in the profile.')
        slot = int(k)
        if slot in result:
            raise ValueError('Duplicate slot in the profile.')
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
        raise ValueError('Invalid last-write record.')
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
        raise RuntimeError('LED effect readback did not match. Keys may already have changed.')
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
        self.rgb_note = tk.StringVar(value="RGB settings have not been read from the device yet.")
        self.busy = False
        self.events = queue.Queue()
        self.modifiers = [tk.BooleanVar() for _ in range(4)]
        self.kind = tk.StringVar(value='key')
        self.key = tk.StringVar(value='F12')
        self.selection_text = tk.StringVar(value='Select a key or encoder action')
        self.status = tk.StringVar(value='Ready. Connect the F_K12 and click “Check USB”.')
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
            self.status.set(f'Profile {Path(profile_path).name} loaded in the editor. The device was not changed.')
            self.log('Profile: ' + str(profile_path))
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
        self.connect_btn = ttk.Button(top, text='Check USB', command=self.check_usb)
        self.connect_btn.pack(side='right')
        self.rgb_btn = ttk.Button(top, text='RGB lighting…', command=self.open_rgb)
        self.rgb_btn.pack(side='right', padx=8)
        self.sync_btn = ttk.Button(top, text='Refresh view', command=lambda: self.sync_write_state(force=True))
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
        pad = ttk.LabelFrame(main, text='Macropad — encoders at the bottom', padding=12)
        pad.grid(row=0, column=0, sticky='nsew', padx=(0, 14))
        for col in range(3):
            pad.columnconfigure(col, weight=1)
        number = 0
        for row, slots in enumerate(KEY_LAYOUT):
            for col, slot in enumerate(slots):
                number += 1
                self.names[slot] = f'Key {number} — row {row+1}, column {col+1}'
                btn = tk.Button(pad, text=f'{number}\nUnassigned', height=2,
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
            box = ttk.LabelFrame(enc, text=name + ' · experimental', padding=6)
            box.grid(row=0, column=col, sticky='nsew', padx=4)
            enc.columnconfigure(col, weight=1)
            for r, (action, slot) in enumerate(zip(('Left ↶', 'Push', 'Right ↷'), slots)):
                self.names[slot] = f'{name}: {action}'
                btn = tk.Button(box, text=action + '\nUnassigned', width=20,
                                bg=PANEL, fg=FG, activebackground=ACCENT,
                                activeforeground=GOLD, relief='flat', bd=2,
                                highlightthickness=2, highlightbackground=PANEL,
                                command=lambda s=slot: self.select_slot(s))
                btn.grid(row=r, column=0, sticky='ew', pady=3)
                box.columnconfigure(0, weight=1)
                self.buttons[slot] = (btn, action)
        editor = ttk.LabelFrame(main, text='Assignment', padding=15)
        editor.grid(row=0, column=1, sticky='nsew')
        editor.columnconfigure(0, weight=1)
        ttk.Label(editor, textvariable=self.selection_text, wraplength=390,
                  font=('DejaVu Sans', 11, 'bold')).grid(row=0, column=0, sticky='w', pady=(0, 18))
        types = ttk.Frame(editor)
        types.grid(row=1, column=0, sticky='w')
        ttk.Radiobutton(types, text='Key / shortcut', variable=self.kind,
                        value='key', command=self.update_kind).pack(anchor='w')
        ttk.Radiobutton(types, text='Media key', variable=self.kind, value='media',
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
        ttk.Button(editor, text='Stage assignment', command=self.prepare).grid(row=4, column=0, sticky='ew', pady=5)
        self.write_one = ttk.Button(editor, text='Write selected assignment to device', command=self.write_selected)
        self.write_one.grid(row=5, column=0, sticky='ew', pady=5)
        self.write_pending = ttk.Button(editor, text='Write all staged assignments', command=self.write_all)
        self.write_pending.grid(row=6, column=0, sticky='ew', pady=5)
        ttk.Label(editor, text='This view does not read the device keymap.',
                  foreground=MUTED, wraplength=390).grid(row=8, column=0, sticky='w', pady=(0, 12))
        profiles = ttk.Frame(editor)
        profiles.grid(row=9, column=0, sticky='ew')
        self.save_profile_btn = ttk.Menubutton(profiles, text='Save profile ▾')
        save_menu = tk.Menu(self.save_profile_btn, tearoff=False, bg=PANEL, fg=FG,
                            activebackground=ACCENT, activeforeground=GOLD)
        save_menu.add_command(label='All local assignments…', command=self.export_profile)
        save_menu.add_command(label='Staged assignments only…',
                              command=lambda: self.export_profile(prepared_only=True))
        self.save_profile_btn.configure(menu=save_menu)
        self.save_profile_btn.pack(side='left', padx=(0, 6))
        self.import_btn = ttk.Button(profiles, text='Load profile…', command=self.import_profile)
        self.import_btn.pack(side='left')
        ttk.Label(editor, text='Loaded profile assignments are turquoise. '
                  'To stage the full profile, click “Stage entire profile” first.', foreground=MUTED,
                  wraplength=390).grid(row=10, column=0, sticky='w', pady=10)
        self.prepare_all_btn = ttk.Button(editor, text='Stage entire profile', command=self.prepare_all)
        self.prepare_all_btn.grid(row=11, column=0, sticky='ew', pady=(0, 4))
        ttk.Checkbutton(editor, text='Include LED settings (configure in RGB…)',
                        variable=self.profile_rgb_enabled, command=self.remember).grid(
                            row=12, column=0, sticky='w', pady=(2, 4))
        bottom = ttk.Frame(self, padding=(18, 12))
        bottom.grid(row=3, column=0, sticky='nsew')
        bottom.columnconfigure(0, weight=1)
        bottom.rowconfigure(1, weight=1)
        ttk.Label(bottom, text='Communication log').grid(row=0, column=0, sticky='w')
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
                self.log('Local assignments loaded. Nothing was automatically written to the device.')
        except (OSError, ValueError) as error:
            self.log('Could not load local profile: ' + str(error))
        self.refresh()

    def remember(self):
        try:
            payload = profile_payload(self.entries, self.profile_rgb_descriptor())
            payload['prepared_slots'] = sorted(self.prepared)
            save_json(AUTOSAVE, payload)
        except OSError as error:
            self.log('Could not save local assignments: ' + str(error))
        except (ValueError, tk.TclError) as error:
            self.log('Local assignments not saved — check LED settings: ' + str(error))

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
            self.rgb_note.set('LED settings loaded from profile; not yet sent to the device.')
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
        self.key.set(MEDIA_LABELS.get(entry['key'], entry['key']) if entry['kind'] == 'media' else entry['key'])
        for bit, variable in zip((1, 2, 4, 8), self.modifiers):
            variable.set(bool(entry['mods'] & bit))
        self.refresh()

    def update_kind(self):
        media = self.kind.get() == 'media'
        values = list(MEDIA_CHOICES if media else KEYS)
        self.combo.configure(values=values)
        if self.key.get() not in values:
            self.key.set(values[0])
        for checkbox, variable in zip(self.checks, self.modifiers):
            checkbox.configure(state='disabled' if media else 'normal')
            if media:
                variable.set(False)

    def edited_entry(self):
        key = MEDIA_CHOICES.get(self.key.get(), self.key.get()) if self.kind.get() == 'media' else self.key.get()
        return validate_entry({'kind': self.kind.get(), 'key': key,
                               'mods': sum(bit for bit, v in zip((1, 2, 4, 8), self.modifiers) if v.get())})

    def prepare(self):
        if self.busy:
            return
        if self.selected is None:
            messagebox.showinfo('Selection', 'Select a key or encoder action first.')
            return
        try:
            entry = self.edited_entry()
        except ValueError as error:
            messagebox.showerror('Assignment', str(error))
            return
        self.entries[self.selected] = entry
        self.prepared.add(self.selected)
        self.remember()
        self.status.set('Staged: ' + self.names[self.selected] + ' → ' + label(entry))
        self.refresh()

    def prepare_all(self):
        if self.busy:
            return
        self.prepared.update(self.entries)
        self.remember()
        self.status.set(f'Staged {len(self.prepared)} assignments. Nothing written yet.')
        self.refresh()

    def sync_write_state(self, merge=True, force=False):
        if self.busy:
            return
        try:
            result = read_write_state()
        except (OSError, ValueError) as error:
            if not self.state_error_reported:
                self.log('Could not load last-write record: ' + str(error))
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
            text = f"USB write in progress: {state.get('written', 0)}/{state.get('total', '?')}."
        else:
            source = Path(str(state.get('source', ''))).name
            text = ('Transfer interrupted; green marks only known acknowledged assignments. '
                    if state.get('failed') else 'Last acknowledged write: ' + source + '. ')
            text += 'This is the application record, not a keymap read from the device.'
            if self.prepared:
                text += f' Saved {len(self.prepared)} staged assignments.'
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
            messagebox.showinfo('Selection', 'Select a key or encoder action first.')
            return
        try:
            entry = self.edited_entry()
        except ValueError as error:
            messagebox.showerror('Assignment', str(error))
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
            messagebox.showerror('Profile LED settings', str(error), parent=self)
            return
        if not pending and rgb is None:
            messagebox.showinfo('Assignments', 'No staged assignments to write.')
            return
        self.start_job(pending, rgb=('profile', rgb) if rgb is not None else None)

    def start_job(self, jobs, rgb=None):
        if self.busy:
            return
        self.busy = True
        self.status.set('Communicating with RGB controller…' if rgb else 'Checking USB…' if not jobs else f'Writing {len(jobs)} assignments…')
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
                    message = 'USB access denied. Run in a terminal: bash dozvole_usb.sh'
                else:
                    message = str(error)
                record('INTERRUPTED: ' + message)
                self.events.put(('error', message))
            finally:
                try:
                    folder = CONFIG / 'logs'
                    name = datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.log'
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder/name).write_text('\n'.join(records)+'\n', encoding='utf-8')
                except OSError as error:
                    self.events.put(('log', 'Could not save write record: '+str(error)))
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
                    self.status.set('USB communication works — model F_K12.' if event[1] == 0 else
                                    f'Device acknowledged {event[1]} writes. Check the result using the physical keys.')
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
                    text = ('Read: ' if event[1] == 'read' else 'Parameters written and read back; check the lights: ') + RGB_EFFECTS[event[2]]
                    self.rgb_note.set(text)
                    self.status.set(text)
                    self.refresh()
                elif event[0] == 'rgb_done':
                    self.busy = False
                    self.rgb_choice.set(RGB_EFFECTS[event[2]])
                    self.update_rgb_controls()
                    text = ('Read: ' if event[1] == 'read' else 'Command acknowledged; check the lights: ') + RGB_EFFECTS[event[2]]
                    self.rgb_note.set(text)
                    self.status.set(text)
                    self.refresh()
                elif event[0] == 'error':
                    self.busy = False
                    self.status.set('Interrupted: '+event[1])
                    self.refresh()
                    messagebox.showerror('USB communication', event[1])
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
        window.title('Feima main — color and brightness ' + VERSION)
        window.configure(bg=BG)
        window.resizable(False, False)
        content = ttk.Frame(window, padding=20)
        content.pack(fill='both', expand=True)
        ttk.Label(content, text='RGB lighting', foreground=GOLD, font=('DejaVu Sans', 16, 'bold')).pack(anchor='w')
        ttk.Label(content, text='Effect, color and five brightness levels', foreground=MUTED).pack(anchor='w', pady=(4, 14))
        self.rgb_combo = ttk.Combobox(
            content,
            values=tuple(name for name in RGB_EFFECTS if name != 'Music'),
            textvariable=self.rgb_choice,
                                     state='readonly', width=42)
        self.rgb_combo.pack(fill='x', pady=4)
        self.rgb_combo.bind('<<ComboboxSelected>>', lambda event: self.update_rgb_controls())
        self.rgb_widgets = []
        buttons = ttk.Frame(content)
        buttons.pack(fill='x', pady=10)
        for title, action in (
                ('Read from device', lambda: self.start_job([], rgb=('read', None))),
                ('Change effect only', self.apply_rgb),
                ('Turn RGB off', lambda: self.start_job([], rgb=('write', 6)))):
            button = ttk.Button(buttons, text=title, command=action)
            button.pack(side='left', padx=(0, 6))
            self.rgb_widgets.append(button)
        settings = ttk.LabelFrame(content, text='Color and brightness of selected effect', padding=12)
        settings.pack(fill='x', pady=8)
        self.rgb_scale = tk.Scale(settings, from_=1, to=5, resolution=1,
                                  orient='horizontal', variable=self.rgb_brightness,
                                  label='Brightness: 1–5', bg=BG, fg=FG,
                                  troughcolor=PANEL, highlightthickness=0,
                                  activebackground=ACCENT)
        self.rgb_scale.pack(fill='x', pady=(0, 12))
        self.rgb_color_check = ttk.Checkbutton(settings, text='Apply selected color',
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
        self.rgb_pick_btn = ttk.Button(colors, text='Choose color…', command=self.choose_rgb_color)
        self.rgb_pick_btn.pack(side='left')
        self.rgb_apply_settings = ttk.Button(settings, text='Apply color and brightness', command=self.apply_rgb_settings)
        self.rgb_apply_settings.pack(fill='x', pady=(4, 0))
        self.rgb_note_label = ttk.Label(content, textvariable=self.rgb_note, foreground=CYAN, wraplength=560)
        self.rgb_note_label.pack(anchor='w', pady=8)
        ttk.Label(content, text='You can also type a HEX color using your main keyboard. '
                  'Values are sent only when you click Apply. '
                  'Color cycle supports brightness; Music and Off retain their own parameters.',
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
        _, color = colorchooser.askcolor(color=initial, parent=self.rgb_window, title='Macropad color')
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
            messagebox.showerror('RGB settings', str(error), parent=self.rgb_window)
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
            messagebox.showerror('Profile LED settings', str(error), parent=self)
            return
        if prepared_only and not entries and rgb is None:
            messagebox.showinfo('Profile', 'No staged assignments.\n'
                                'Click “Stage assignment” for the keys you want in this profile.\n'
                                'Save orange assignments before writing them to the device.', parent=self)
            return
        title = 'Save staged assignments only' if prepared_only else 'Save all local assignments'
        path = filedialog.asksaveasfilename(parent=self, title=title,
                                          defaultextension='.json', filetypes=[('Feima main profile', '*.json')])
        if path:
            try:
                save_json(Path(path), profile_payload(entries, rgb))
                self.log(f'Profile saved: {Path(path).name} — {len(entries)} assignments; '
                         f'LED: {"yes" if rgb is not None else "no"}. The macropad was not changed.')
            except (OSError, ValueError) as error:
                messagebox.showerror('Profile', str(error))

    def import_profile(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self, filetypes=[('Feima main profile', '*.json')])
        if path:
            try:
                _, entries, rgb = load_profile_document(path)
            except (OSError, ValueError) as error:
                messagebox.showerror('Profile', str(error))
                return
            self.entries = entries
            self.load_rgb_descriptor(rgb)
            self.prepared.clear()
            self.selected = None
            self.selection_text.set('Select a key or encoder action')
            self.remember()
            self.refresh()
            self.status.set('Profile loaded in the editor. The device was not changed.')

    def close(self):
        if self.busy:
            messagebox.showinfo('USB communication', 'Wait for the transfer to finish before closing.')
            return
        self.remember()
        self.destroy()


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key: ' + key)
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
        print('The profile is empty. Nothing was written.', file=sys.stderr)
        return 2
    records = CONFIG / 'logs'
    try:
        records.mkdir(parents=True, exist_ok=True)
        logpath = records / (datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '_cli.log')
        logfile = logpath.open('x', encoding='utf-8')
    except OSError as error:
        print('Cannot open the communication log; nothing was written: ' + str(error), file=sys.stderr)
        return 1
    written = 0
    start = time.monotonic()
    with logfile:
        def record(text):
            logfile.write(text + '\n')
            logfile.flush()
            if not text.startswith(('TX ', 'RX ')):
                print(text, flush=True)
        record(f'Feima main {VERSION} — applying profile: {path}')
        record(f'Assignments: {len(entries)}; post-ack delay: {ack_pause:g} s.')
        if rgb is not None:
            record('LED settings will be applied after all listed keys are written successfully.')
        if ack_pause < 1:
            record('EXPERIMENTAL FAST TRANSFER: the shorter delay has not been verified on this device.')
        record('Do not press keys or unplug the macropad during a transfer.')
        record('Log: ' + str(logpath))
        try:
            with Device(record, ack_pause=ack_pause) as device:
                def on_written(slot, entry):
                    nonlocal written
                    written += 1
                    record(f'Acknowledged {written}/{len(entries)} assignments.')
                transfer_entries(device, sorted(entries.items()), str(path), on_written, rgb=rgb)
        except KeyboardInterrupt:
            record(f'INTERRUPTED: acknowledged {written}/{len(entries)} assignments. '
                   'The last assignment may be partially written; there is no automatic rollback.')
            return 130
        except Exception as error:
            message = ('USB access denied. Run: bash dozvole_usb.sh' if isinstance(error, PermissionError)
                       else str(error))
            record(f'ERROR: {message}')
            record(f'Acknowledged {written}/{len(entries)} assignments. Transfer stopped; '
                   'the unacknowledged assignment may be partially written. There is no automatic rollback.')
            return 1
        record(f'DONE: device acknowledged {written} writes in {time.monotonic()-start:.1f} s. '
               'Exiting. Check the result using the physical keys.')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=f'Feima main {VERSION}: opens the editor without arguments; a JSON argument applies a profile and exits.')
    parser.add_argument('profile', nargs='?', help='Feima main JSON profile')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true', help='Apply the profile and exit (default with a JSON argument)')
    mode.add_argument('--edit', action='store_true', help='Load the profile in the editor without writing to USB')
    mode.add_argument('--dry-run', action='store_true', help='Validate and display the profile without a window or USB access')
    parser.add_argument('--exit', action='store_true', help='Compatibility option for apply mode; exit is already automatic')
    parser.add_argument('--ack-pause', type=float, default=1.0, metavar='SECONDS',
                        help='Experimental post-ack delay (0.1–2 seconds; stable default: 1)')
    parser.add_argument('--version', action='version', version=VERSION)
    parser.add_argument('--keep-menu-key', action='store_true',
                        help='Preserve the right encoder push action (for Feima menu)')
    args = parser.parse_args(argv)
    if not math.isfinite(args.ack_pause) or not 0.1 <= args.ack_pause <= 2:
        parser.error('--ack-pause must be between 0.1 and 2 seconds.')
    if not args.profile and (args.apply or args.edit or args.dry_run or args.exit or args.keep_menu_key or args.ack_pause != 1):
        parser.error('This option requires a JSON profile.')
    if args.exit and (args.edit or args.dry_run):
        parser.error('--exit is only available when applying a profile.')
    if args.edit and args.ack_pause != 1:
        parser.error('--ack-pause applies to CLI writes, not the editor.')
    entries = None
    rgb = None
    path = None
    if args.profile:
        try:
            path, entries, rgb = load_profile_document(args.profile)
            if args.keep_menu_key and MENU_SLOT in entries:
                entries.pop(MENU_SLOT)
                print('Right encoder push action preserved (Ctrl+Shift+F12 for the menu).')
            if not entries and rgb is None:
                raise ValueError('The profile has no assignments to apply.')
        except (OSError, ValueError, RecursionError) as error:
            print('Profile not loaded; nothing was written: ' + str(error), file=sys.stderr)
            return 2
        if args.dry_run:
            print(f'Profile is valid: {path}\nAssignments: {len(entries)}. No USB access.')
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
        print('Unable to open the GUI: ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
