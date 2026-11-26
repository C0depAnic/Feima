#!/usr/bin/env python3
"""Feima menu — launcher with an independent character panel."""
import copy
import fcntl
import json
import os
from pathlib import Path
import queue
import shlex
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

from Feima_main import (CONFIG, BG, PANEL, FG, MUTED, ACCENT, MENU_SLOT,
                         MENU_ENTRY, VERSION, load_profile_document,
                         profile_payload, read_write_state, save_json)

# Menu palette; device/profile RGB values are independent of the UI theme.
BG = '#000000'
PANEL = '#28272A'
FG = '#F1ECE7'
MUTED = '#A9A0A7'
ACCENT = '#713C64'
GOLD = '#F6A62A'
CYAN = '#43B7C4'
MENU_VERSION = '0.9'

HERE = Path(__file__).resolve().parent
SETTINGS = CONFIG / 'meni.json'


def parse_menu(data):
    if not isinstance(data, dict) or data.get('format') != 'cyber-feima-menu' or data.get('version') != 1:
        raise ValueError('Nepoznat format Cyber menija.')
    actions = data.get('actions')
    if not isinstance(actions, list) or len(actions) > 100:
        raise ValueError('Neispravan spisak stavki menija.')
    result = []
    for action in actions:
        if not isinstance(action, dict) or not isinstance(action.get('name'), str) or not action['name'].strip():
            raise ValueError('Svaka stavka mora imati naziv.')
        kind = action.get('kind')
        if kind == 'profile' and isinstance(action.get('path'), str) and action['path'] and '\x00' not in action['path']:
            result.append({'kind': kind, 'name': action['name'], 'path': action['path']})
        elif kind == 'program' and isinstance(action.get('argv'), list) and action['argv'] and all(
                isinstance(part, str) and '\x00' not in part for part in action['argv']):
            result.append({'kind': kind, 'name': action['name'], 'argv': action['argv']})
        else:
            raise ValueError('Neispravna komanda ili putanja u meniju.')
    return result


def default_menu():
    return [
        {'kind': 'program', 'name': 'Feima main',
         'argv': ['python3', 'Feima_main.py']},
        {'kind': 'profile', 'name': 'Numerički profil — primer', 'path': 'numericka.json'},
        {'kind': 'profile', 'name': 'Alternativni profil — primer', 'path': 'alternativna.json'},
    ]



def resolve_profile_path(filename):
    """Menu-relative paths are anchored to this installation, never the shell cwd."""
    path = Path(filename).expanduser()
    return (path if path.is_absolute() else HERE / path).resolve()


def stored_profile_path(filename):
    """Keep bundled/local profiles portable; preserve explicit external paths."""
    path = resolve_profile_path(filename)
    try:
        return path.relative_to(HERE).as_posix()
    except ValueError:
        return str(path)


def program_command(argv):
    """Resolve only the bundled main shortcut; external commands stay untouched."""
    if (len(argv) >= 2 and Path(argv[0]).name in ('python', 'python3', Path(sys.executable).name)
            and argv[1] == 'Feima_main.py'):
        return [sys.executable, str(HERE / 'Feima_main.py'), *argv[2:]]
    return list(argv)


def profile_command(filename):
    path, entries, rgb = load_profile_document(resolve_profile_path(filename))
    if not {s: e for s, e in entries.items() if s != MENU_SLOT} and rgb is None:
        raise ValueError('Profil sadrži samo zaštićeni taster menija ili je prazan.')
    return [sys.executable, str(HERE / 'Feima_main.py'), str(path),
            '--ack-pause', '0.1', '--keep-menu-key']


class Menu(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Feima menu ' + MENU_VERSION)
        self.configure(bg=BG)
        self.geometry('820x700')
        self.minsize(720, 560)
        self.busy = False
        self.child = None
        self.events = queue.Queue()
        self.buttons = []
        self.actions = default_menu()
        self.status = tk.StringVar(value='Izaberi profil ili program • Esc zatvara meni')
        self.active = tk.StringVar(value='')
        self.configure_dialogs()
        try:
            if SETTINGS.exists():
                self.actions = parse_menu(json.loads(SETTINGS.read_text(encoding='utf-8')))
        except (OSError, ValueError) as error:
            messagebox.showerror('Feima menu', 'Meni nije učitan. Fajl nije prepisan.\n' + str(error), parent=self)
            self.destroy()
            raise RuntimeError('Neispravna konfiguracija menija.') from error
        self.columnconfigure(0, weight=1, minsize=390)
        self.columnconfigure(1, weight=0, minsize=240)
        self.rowconfigure(2, weight=1)
        tk.Label(self, text='Feima menu', bg=BG, fg=GOLD,
                 font=('DejaVu Sans', 22, 'bold')).grid(
                     row=0, column=0, sticky='w', padx=20, pady=(16, 4))
        self.active_label = tk.Label(self, textvariable=self.active, bg=BG, fg=CYAN,
                                    wraplength=420, justify='left')
        self.active_label.grid(row=1, column=0, sticky='w', padx=20)
        self.body = tk.Frame(self, bg=BG)
        self.body.grid(row=2, column=0, sticky='nsew', padx=(18, 8), pady=12)
        self.canvas = tk.Canvas(self.body, bg=BG, highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        # Scrollbar is to the right of the character, but scrolls only the list.
        from tkinter import ttk
        style = ttk.Style(self)
        style.configure('Feima.Vertical.TScrollbar', background=PANEL,
                        troughcolor=BG, arrowcolor=GOLD, bordercolor=BG,
                        lightcolor=PANEL, darkcolor=PANEL)
        style.map('Feima.Vertical.TScrollbar', background=[('active', ACCENT)])
        scroll = ttk.Scrollbar(self, command=self.canvas.yview,
                               style='Feima.Vertical.TScrollbar')
        scroll.grid(row=0, column=2, rowspan=6, sticky='ns', padx=(0, 10), pady=16)
        self.canvas.configure(yscrollcommand=scroll.set)
        self.list_frame = tk.Frame(self.canvas, bg=BG)
        self.canvas_item = self.canvas.create_window(0, 0, window=self.list_frame, anchor='nw')
        self.list_frame.bind('<Configure>', lambda _: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>', self.resize_list)
        self.bind('<Button-4>', lambda _: self.move_focus(-1))
        self.bind('<Button-5>', lambda _: self.move_focus(1))
        self.art = tk.Label(self, bg=BG, bd=0, highlightthickness=0)
        self.art.grid(row=0, column=1, rowspan=6, sticky='nsew', padx=(0, 8), pady=12)
        self.art_original = None
        self.art_photo = None
        self.art_resize_job = None
        self.load_art()
        self.art.bind('<Configure>', self.schedule_art_resize)
        self.status_label = tk.Label(self, textvariable=self.status, bg=BG, fg=FG,
                                    wraplength=420, justify='left')
        self.status_label.grid(row=3, column=0, sticky='ew', padx=20, pady=(0, 8))
        bar = tk.Frame(self, bg=BG)
        bar.grid(row=4, column=0, sticky='w', padx=18, pady=(0, 8))
        self.add_profile_btn = self.button(bar, '+ Profil', self.add_profile)
        self.add_program_btn = self.button(bar, '+ Program', self.add_program)
        self.manage_btn = self.button(bar, 'Uredi spisak', self.manage)
        controls = tk.Frame(self, bg=BG)
        controls.grid(row=5, column=0, sticky='w', padx=18, pady=(0, 16))
        self.key_btn = self.button(controls, 'Podesi taster menija', self.setup_key)
        self.close_btn = self.button(controls, 'Zatvori', self.close)
        self.controls = [self.add_profile_btn, self.add_program_btn, self.manage_btn, self.key_btn, self.close_btn]
        self.bind('<Escape>', lambda _: self.close())
        self.bind('<Down>', lambda _: self.move_focus(1))
        self.bind('<Up>', lambda _: self.move_focus(-1))
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.rebuild()
        self.after(100, self.poll)
        self.after(150, self.present)

    def load_art(self):
        path = HERE / 'feima_menu.png'
        try:
            try:
                from PIL import Image, ImageTk
                self.art_original = Image.open(path).convert('RGBA')
                self.art_backend = 'pillow'
            except ImportError:
                self.art_original = tk.PhotoImage(file=str(path))
                self.art_backend = 'tk'
        except (OSError, tk.TclError):
            self.art.configure(text='Feima', fg=GOLD, font=('DejaVu Sans', 18, 'bold'))

    def schedule_art_resize(self, event=None):
        if self.art_resize_job is not None:
            self.after_cancel(self.art_resize_job)
        self.art_resize_job = self.after(80, self.resize_art)

    def resize_art(self):
        self.art_resize_job = None
        if self.art_original is None:
            return
        width = max(1, self.art.winfo_width() - 8)
        height = max(1, self.art.winfo_height() - 8)
        if self.art_backend == 'pillow':
            from PIL import Image, ImageTk
            artwork = self.art_original.copy()
            artwork.thumbnail((width, height), Image.Resampling.LANCZOS)
            self.art_photo = ImageTk.PhotoImage(artwork, master=self)
        else:
            # Tk-only fallback: no new package is required on the user's PC.
            import math
            factor = max(1, math.ceil(max(self.art_original.width() / width,
                                          self.art_original.height() / height)))
            self.art_photo = self.art_original.subsample(factor, factor)
        self.art.configure(image=self.art_photo)

    def resize_list(self, event):
        self.canvas.itemconfigure(self.canvas_item, width=event.width)
        self.active_label.configure(wraplength=max(200, event.width))
        self.status_label.configure(wraplength=max(200, event.width))
        for button in self.buttons:
            button.configure(wraplength=max(100, event.width - 75))

    def configure_dialogs(self):
        for option, value in (('foreground', '#161b22'), ('background', '#ffffff'),
                              ('insertBackground', '#161b22'), ('selectBackground', ACCENT),
                              ('selectForeground', '#ffffff')):
            self.option_add('*Entry.' + option, value)
        from tkinter import ttk
        style=ttk.Style(self);style.theme_use('clam')
        style.configure('TEntry',foreground='#161b22',fieldbackground='#ffffff',insertcolor='#161b22')

    def button(self, parent, title, command):
        button = tk.Button(parent, text=title, command=command, bg=PANEL, fg=FG,
                           activebackground=ACCENT, activeforeground=GOLD, relief='flat', padx=10, pady=2)
        button.pack(side='left', padx=(0, 6))
        button.bind('<Return>', lambda _: button.invoke())
        return button

    def present(self):
        self.lift();self.focus_force()
        if self.buttons: self.buttons[0].focus_set()

    def move_focus(self, offset):
        if self.busy or not self.buttons: return
        focused = self.focus_get()
        index = self.buttons.index(focused) if focused in self.buttons else -1
        button = self.buttons[(index + offset) % len(self.buttons)]
        button.focus_set()
        self.update_idletasks()
        row = button.master
        top, bottom = row.winfo_y(), row.winfo_y() + row.winfo_height()
        visible_top = self.canvas.canvasy(0)
        visible_bottom = visible_top + self.canvas.winfo_height()
        total = max(1, self.list_frame.winfo_height())
        if top < visible_top:
            self.canvas.yview_moveto(top / total)
        elif bottom > visible_bottom:
            self.canvas.yview_moveto((bottom - self.canvas.winfo_height()) / total)
        return 'break'

    def rebuild(self):
        for widget in self.list_frame.winfo_children(): widget.destroy()
        self.buttons = []
        try:
            state = read_write_state()
            if state and not state[0]['in_progress'] and not state[0].get('failed'):
                self.active.set('Poslednji upis: ' + Path(state[0]['source']).name)
            else:
                self.active.set('Poslednji profil nije potvrđen ili još nije zabeležen.')
        except (OSError, ValueError):
            self.active.set('Zapis poslednjeg profila nije dostupan.')
        for i, action in enumerate(self.actions):
            color = GOLD
            if action['kind']=='profile':
                try:
                    _, _, rgb = load_profile_document(resolve_profile_path(action['path']))
                    if rgb and 'color' in rgb: color = rgb['color']
                except (OSError,ValueError): color=MUTED
            row=tk.Frame(self.list_frame,bg=PANEL)
            row.pack(fill='x',pady=4)
            tk.Label(row,text='●' if action['kind']=='profile' else '▶',
                     bg=PANEL,fg=color,font=('DejaVu Sans',14),padx=10).pack(side='left')
            btn = tk.Button(row, text=action['name'], anchor='w', bg=PANEL, fg=FG,
                            activebackground=ACCENT, activeforeground=GOLD,
                            font=('DejaVu Sans', 12), relief='flat', padx=12,pady=5,
                            wraplength=max(100, self.canvas.winfo_width()-75), justify='left',
                            highlightthickness=2,
                            highlightbackground=PANEL,
                            highlightcolor=CYAN,
                            takefocus=True,
                            command=lambda idx=i: self.activate(idx))
            btn.pack(side='left',fill='x',expand=True)
            btn.bind('<Return>',lambda _, b=btn:b.invoke())
            self.buttons.append(btn)
        if not self.actions:
            tk.Label(self.list_frame,text='Dodaj profil ili program dugmadima ispod.',bg=BG,fg=MUTED).pack(pady=20)

    def commit_actions(self, proposed):
        data={'format':'cyber-feima-menu','version':1,'actions':proposed}
        try:
            parse_menu(data); save_json(SETTINGS,data)
        except (OSError,ValueError) as error:
            messagebox.showerror('Čuvanje menija',str(error),parent=self);return False
        self.actions=proposed;self.rebuild();return True

    def add_profile(self):
        if self.busy:return
        path=filedialog.askopenfilename(parent=self,title='Profil za meni',initialdir=str(HERE),filetypes=[('Feima profil','*.json')])
        if not path:return
        try:
            profile_command(path)
        except (OSError,ValueError) as error:
            messagebox.showerror('Profil',str(error),parent=self);return
        name=simpledialog.askstring('Naziv','Naziv u meniju:',initialvalue=Path(path).stem,parent=self)
        if name and name.strip():
            self.commit_actions(self.actions+[{'kind':'profile','name':name.strip(),'path':stored_profile_path(path)}])

    def add_program(self):
        if self.busy:return
        name=simpledialog.askstring('Program','Naziv u meniju:',parent=self)
        if not name or not name.strip():return
        text=simpledialog.askstring('Komanda','Komanda i argumenti (npr. konsole):\nPutanje sa razmacima stavi pod navodnike.',parent=self)
        if not text:return
        try:
            argv=shlex.split(text)
            if not argv:raise ValueError('Komanda je prazna.')
            action={'kind':'program','name':name.strip(),'argv':argv}
            self.commit_actions(self.actions+[action])
        except ValueError as error:messagebox.showerror('Komanda',str(error),parent=self)

    def manage(self):
        if self.busy:return
        window=tk.Toplevel(self);window.title('Stavke menija');window.configure(bg=BG)
        window.geometry('480x360');window.transient(self)
        items=copy.deepcopy(self.actions)
        listing=tk.Listbox(window,bg=PANEL,fg=FG,selectbackground=ACCENT,selectforeground=FG,exportselection=False)
        listing.pack(fill='both',expand=True,padx=12,pady=12)
        def redraw(selected=0):
            listing.delete(0,'end')
            for a in items:listing.insert('end',a['name'])
            if items:listing.selection_set(min(selected,len(items)-1))
        def selected():
            return listing.curselection()[0] if listing.curselection() else None
        def move(delta):
            i=selected()
            if i is not None and 0<=i+delta<len(items):
                items[i],items[i+delta]=items[i+delta],items[i];redraw(i+delta)
        def remove():
            i=selected()
            if i is not None:items.pop(i);redraw(i)
        def rename():
            i=selected()
            if i is None:return
            title=simpledialog.askstring('Naziv','Novi naziv:',initialvalue=items[i]['name'],parent=window)
            if title and title.strip():items[i]['name']=title.strip();redraw(i)
        bar=tk.Frame(window,bg=BG);bar.pack(padx=12,pady=(0,8))
        for title, command in (('Gore',lambda:move(-1)),('Dole',lambda:move(1)),('Naziv',rename),('Ukloni',remove)):
            self.button(bar,title,command)
        bottom=tk.Frame(window,bg=BG);bottom.pack(pady=(0,12))
        self.button(bottom,'Sačuvaj',lambda:window.destroy() if self.commit_actions(items) else None)
        self.button(bottom,'Otkaži',window.destroy)
        redraw();window.grab_set();self.wait_window(window)

    def activate(self,index):
        if self.busy:return
        action=self.actions[index]
        if action['kind']=='profile':
            try:command=profile_command(action['path'])
            except (OSError,ValueError) as error:
                messagebox.showerror('Profil',str(error),parent=self);return
            self.run_transfer(command,action['name'],close_after=True)
        else:
            try:
                subprocess.Popen(program_command(action['argv']),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,start_new_session=True)
            except OSError as error:
                messagebox.showerror('Pokretanje',str(error),parent=self);return
            self.destroy()

    def setup_key(self):
        if self.busy:return
        path=CONFIG/'taster_menija.json'
        try:save_json(path,profile_payload({MENU_SLOT:MENU_ENTRY}))
        except OSError as error:
            messagebox.showerror('Taster menija',str(error),parent=self);return
        command=[sys.executable,str(HERE/'Feima_main.py'),str(path),'--ack-pause','0.1']
        self.run_transfer(command,'Ctrl+Shift+F12 — pritisak desnog enkodera',close_after=False)

    def run_transfer(self,command,name,close_after):
        self.busy=True;self.status.set('Primena: '+name+'… Ne pritiskaj makropad tokom prenosa.')
        for b in self.buttons+self.controls:b.configure(state='disabled')
        def work():
            lines=[]
            try:
                self.child=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                            stdin=subprocess.DEVNULL,text=True,encoding='utf-8',errors='replace')
                for line in self.child.stdout:
                    lines.append(line.rstrip());self.events.put(('line',line.rstrip()))
                code=self.child.wait()
                self.events.put(('done',code,name,close_after,'\n'.join(lines[-12:])))
            except OSError as error:self.events.put(('done',1,name,False,str(error)))
        threading.Thread(target=work,daemon=True).start()

    def poll(self):
        try:
            while True:
                event=self.events.get_nowait()
                if event[0]=='line':
                    self.status.set(event[1])
                else:
                    self.busy=False;self.child=None
                    for b in self.controls:b.configure(state='normal')
                    self.rebuild()
                    if event[1]==0:
                        self.status.set('Primena završena: '+event[2])
                        if event[3]:self.after(900,self.close)
                    else:
                        self.status.set('Primena nije završena. Proveri poruku i USB dozvole.')
                        messagebox.showerror('Primena prekinuta',event[4],parent=self)
        except queue.Empty:pass
        self.after(100,self.poll)

    def close(self):
        if not self.busy:self.destroy()


def main():
    CONFIG.mkdir(parents=True,exist_ok=True)
    with (CONFIG/'meni.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print('Feima menu je već otvoren.');return 0
        try:Menu().mainloop()
        except (tk.TclError,RuntimeError) as error:
            print(str(error),file=sys.stderr);return 1
    return 0


if __name__=='__main__':sys.exit(main())
