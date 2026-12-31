"""Create connection configs from a relay address and client credentials."""
from pathlib import Path
import tkinter as tk
import client_theme as ui
from tkinter import ttk, messagebox, filedialog, simpledialog

import config_keys as keys
import relay_profiles as profiles


def passphrase(parent, exporting=False):
    title = 'Export encrypted config' if exporting else 'Import encrypted config'
    prompt = ('Includes private client keys. Use a unique passphrase (12+ characters).'
              if exporting else 'Enter the config passphrase.')
    password = simpledialog.askstring(title, prompt, show='*', parent=parent)
    if password is None:
        raise InterruptedError()
    if exporting:
        if len(password) < 12:
            raise ValueError('Choose a passphrase of at least 12 characters.')
        confirm = simpledialog.askstring(title, 'Repeat the passphrase.', show='*', parent=parent)
        if confirm is None:
            raise InterruptedError()
        if confirm != password:
            raise ValueError('Passphrases do not match.')
    return password


def activation_file(parent):
    path = filedialog.askopenfilename(parent=parent, title='Select the separate activation file',
                                      filetypes=[('LinkFusion activation key', '*.lfkey')])
    if not path:
        raise InterruptedError()
    return keys.read_key(Path(path))


def installed(folder):
    folder = Path(folder)
    data = dict(name=folder.name, keys=keys.folder_keys(folder))
    if (folder/'server.txt').is_file():
        data['server'] = keys.read_key(folder/'server.txt').strip()
    return data


class TextImport(tk.Toplevel):
    def __init__(self, parent, on_saved):
        super().__init__(parent, bg=ui.BG, padx=18, pady=16)
        self.on_saved = on_saved
        self.title('Import config text')
        self.transient(parent)
        self.resizable(False, False)
        tk.Label(self, text='Import text', bg=ui.BG, fg=ui.TEXT, font=(ui.STRONG, 16)).pack(anchor='w', pady=(0, 5))
        tk.Label(self, text='Paste a linkfusion:// config or JSON from a trusted source.',
                 fg=ui.TEXT, bg=self['bg']).pack(anchor='w')
        self.text = tk.Text(self, width=70, height=9, wrap='char', undo=False,
                            bg=ui.FIELD, fg=ui.TEXT, insertbackground=ui.TEXT, relief='flat',
                            highlightbackground=ui.EDGE, highlightcolor=ui.UP, highlightthickness=1,
                            padx=8, pady=8, font=('Consolas', 10))
        self.text.pack(pady=10)
        tk.Label(self, text='This text can contain private keys. Keep it confidential.',
                 fg=ui.GOLD, bg=self['bg']).pack(anchor='w')
        actions = tk.Frame(self, bg=self['bg'])
        actions.pack(fill='x', pady=(12, 0))
        ttk.Button(actions, text='Paste', command=self.paste).pack(side='left')
        ttk.Button(actions, text='Import', style='Primary.TButton', command=self.submit).pack(side='right')
        ttk.Button(actions, text='Cancel', command=self.destroy).pack(side='right', padx=8)
        self.bind('<Escape>', lambda _: self.destroy())
        self.bind('<Control-Return>', lambda _: self.submit())
        self.grab_set()
        self.text.focus_set()

    def paste(self):
        try:
            value = self.clipboard_get()
        except tk.TclError:
            messagebox.showerror('Cannot paste', 'Copy config text first.', parent=self)
            return
        self.text.delete('1.0', 'end')
        self.text.insert('1.0', value)

    def submit(self):
        try:
            name = profiles.import_text(self.text.get('1.0', 'end-1c'), lambda: passphrase(self),
                                        lambda: activation_file(self))
        except InterruptedError:
            return
        except (ValueError, OSError) as exc:
            messagebox.showerror('Cannot import config', str(exc), parent=self)
            return
        self.destroy()
        self.on_saved(name, 'Config imported.')


class ProfileEditor(tk.Toplevel):
    def __init__(self, parent, selected, editing, on_saved, initial=None):
        data = profiles.load(selected) if editing else initial or {}
        if '_envelope' in data:
            raise ValueError('Activated configs are read-only.')
        super().__init__(parent, bg=ui.BG, padx=20, pady=14)
        self.original = data.get('name') if editing else None
        self.on_saved = on_saved
        self.keys = data.get('keys', {}).copy()
        self.title('Edit config' if editing else 'New config')
        self.transient(parent)
        self.resizable(False, False)
        self.bind('<Escape>', lambda _: self.destroy())
        self.fields = {}
        self.labels = {}

        tk.Label(self, text=self.title(), bg=ui.BG, fg=ui.TEXT,
                 font=(ui.STRONG, 16)).grid(row=0, column=0, sticky='w', pady=(0, 14))

        def group(title, column):
            frame = tk.Frame(self, bg=ui.CARD, padx=16, pady=14)
            frame.grid(row=1, column=column, sticky='nsew', padx=(14 if column else 0, 0))
            tk.Label(frame, text=title, bg=ui.CARD, fg=ui.TEXT,
                     font=(ui.STRONG, 13)).grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, 8))
            return frame

        connection = group('Connection', 0)
        credentials = group('Client credentials', 1)

        def field(key, title, index, default='', choices=None):
            row, col = 1 + 2*(index//2), index % 2
            tk.Label(connection, text=title, bg=ui.CARD, fg=ui.MUTED).grid(
                row=row, column=col, sticky='w', padx=(14*col, 0), pady=(6, 3))
            value = tk.StringVar(self, value=data.get(key, default))
            self.fields[key] = value
            if choices:
                widget = ttk.Combobox(connection, textvariable=value, width=17,
                                      values=choices, state='readonly')
            else:
                widget = ttk.Entry(connection, textvariable=value, width=18)
            widget.grid(row=row+1, column=col, sticky='ew', padx=(14*col, 0))
            return widget

        name = field('name', 'Config name', 0)
        field('server', 'Server IPv4', 1)
        field('launcher', 'UDP launcher', 2, 'restricted', profiles.LAUNCHERS)
        field('speed_test', 'Speed test', 3, 'Cloudflare', ('Cloudflare', 'MCI'))
        field('user', 'SSH username', 4, 'linkfusion')
        field('ssh_port', 'SSH port', 5, 22)
        field('udp_port', 'UDP port', 6, 42002)
        field('mptcp_port', 'MPTCP port', 7, 42001)
        self.gaming = tk.BooleanVar(self, value=data.get('gaming', False))
        tk.Checkbutton(connection, text='Relay supports Gaming Mode', variable=self.gaming,
                       bg=ui.CARD, fg=ui.TEXT, selectcolor=ui.BG).grid(
                           row=9, column=0, columnspan=2, sticky='w', pady=(8, 0))
        for row, (key, title) in enumerate(zip(keys.FILES, (
                'SSH client key', 'SSH known_hosts', 'MPTCP client cert',
                'MPTCP client key', 'MPTCP server cert')), 1):
            tk.Label(credentials, text=title, bg=ui.CARD, fg=ui.TEXT).grid(row=row, column=0, sticky='w')
            self.labels[key] = tk.Label(credentials, bg=ui.CARD, fg=ui.DOWN, width=8)
            self.labels[key].grid(row=row, column=1, padx=8)
            actions = tk.Frame(credentials, bg=ui.CARD)
            actions.grid(row=row, column=2, sticky='e', pady=5)
            ttk.Button(actions, text='Browse…', style='Credential.Compact.TButton',
                       command=lambda k=key: self.browse(k)).pack(side='left')
            ttk.Button(actions, width=5, text='Clear', style='Credential.Compact.TButton',
                       command=lambda k=key: self.clear(k)).pack(side='left', padx=(6, 0))
        tk.Label(credentials, bg=ui.CARD, fg=ui.MUTED, anchor='w', wraplength=355, justify='left',
                 text='UDP needs both SSH files. MPTCP needs all three certificate and key files.').grid(
                     row=6, column=0, columnspan=3, sticky='ew', pady=(14, 0))
        actions = tk.Frame(self, bg=ui.BG)
        actions.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(16, 0))
        tk.Label(actions, bg=ui.BG, fg=ui.MUTED,
                 text='Use only client keys. Saved credentials are protected by Windows.').pack(side='left')
        ttk.Button(actions, text='Save config', style='Primary.TButton', command=self.submit).pack(side='right')
        ttk.Button(actions, text='Cancel', command=self.destroy).pack(side='right', padx=8)
        self.refresh()
        self.grab_set()
        name.focus_set()

    def browse(self, key):
        path = filedialog.askopenfilename(parent=self, title=f'Select {key}')
        if path:
            try:
                self.keys[key] = keys.read_key(Path(path))
                self.refresh()
            except (OSError, ValueError) as exc:
                messagebox.showerror('Cannot read credentials', str(exc), parent=self)

    def clear(self, key):
        self.keys.pop(key, None)
        self.refresh()

    def refresh(self):
        for key, label in self.labels.items():
            label.configure(text='Loaded' if key in self.keys else '—')

    def submit(self):
        try:
            values = {k: v.get().strip() for k, v in self.fields.items()}
            for key in profiles.PORTS:
                if not values[key].isascii() or not values[key].isdigit():
                    raise ValueError('Enter numeric ports from 1 to 65535.')
                values[key] = int(values[key])
            values['gaming'] = self.gaming.get()
            if self.keys:
                values['keys'] = self.keys
            name = profiles.save(values, self.original)
        except (ValueError, OSError) as exc:
            messagebox.showerror('Cannot save config', str(exc), parent=self)
            return
        self.destroy()
        self.on_saved(name, 'Config saved.')
