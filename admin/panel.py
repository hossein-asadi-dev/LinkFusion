"""Standalone administrator UI. The consumer process never imports this module."""
from datetime import date, datetime, timezone
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manager

BG, CARD, EDGE = '#0b1322', '#142239', '#263c57'
TEXT, DIM, MINT, SKY, GOLD, RED = '#f3f8ff', '#a6bad6', '#48e2bc', '#82baff', '#ffc976', '#ff928f'


def size(value):
    for unit, divisor in [('TB', 10**12), ('GB', 10**9), ('MB', 10**6), ('kB', 1000)]:
        if value >= divisor:
            return f'{value/divisor:.2f} {unit}'
    return f'{value} B'


def label(parent, text='', color=TEXT, points=10, bold=False):
    return tk.Label(parent, text=text, fg=color, bg=parent['bg'], anchor='w',
                    font=('Segoe UI', points, 'bold' if bold else 'normal'))


def button(parent, text, action, color=CARD, fg=TEXT):
    return tk.Button(parent, text=text, command=action, bg=color, fg=fg,
                     activebackground=SKY, activeforeground=BG, disabledforeground='#738399',
                     padx=14, pady=8, borderwidth=0, cursor='hand2', font=('Segoe UI', 10, 'bold'))


def limits(limit, day):
    if not limit.isascii() or not limit.isdigit() or int(limit) > 10**10:
        raise ValueError('Enter whole MB, or 0 for unlimited data.')
    if day and (date.fromisoformat(day).isoformat() != day or day > '9999-12-30'):
        raise ValueError('Use YYYY-MM-DD or leave the date empty.')
    return dict(limit=int(limit)*10**6, expires=day)


class Editor(tk.Toplevel):
    def __init__(self, panel, row):
        super().__init__(panel.root, bg=BG, padx=22, pady=20)
        self.panel, self.row = panel, row
        title = 'Edit limits' if row else 'Add user'
        self.title('LinkFusion Admin  /  '+title)
        self.transient(panel.root)
        self.resizable(False, False)
        label(self, title, TEXT, 15, True).pack(fill='x')
        self.name = self.field('User ID', row['user'] if row else '',
                               'Starts with a letter. Use letters, digits, _ or - (max 32).')
        if row:
            self.name.configure(state='readonly')
        label(self, 'Max links', TEXT, 10, True).pack(fill='x', pady=(12, 3))
        self.links = ttk.Combobox(self, state='readonly', values=tuple(range(1, 9)))
        self.links.set(str(row.get('max_links', 8) if row else 8))
        self.links.pack(fill='x', ipady=3)
        label(self, 'Simultaneous network links shared across UDP and MPTCP.', DIM, 9).pack(fill='x')
        self.limit = self.field('Total data limit (MB)', str(row['limit']//10**6) if row else '0',
                                '0 means unlimited. Includes upload and download on both modes.')
        self.day = self.field('Last valid day (UTC)', row['expires'] if row else '',
                              'YYYY-MM-DD   ·   Leave empty for no account expiry.')
        self.error = label(self, '', RED)
        self.error.pack(fill='x', pady=8)
        controls = tk.Frame(self, bg=BG)
        controls.pack(fill='x')
        button(controls, 'Save limits' if row else 'Create user', self.submit, MINT, BG).pack(side='right')
        button(controls, 'Cancel', self.destroy).pack(side='right', padx=8)
        self.bind('<Escape>', lambda e: self.destroy())
        self.bind('<Return>', lambda e: self.submit())
        self.grab_set()
        (self.limit if row else self.name).focus_set()

    def field(self, title, default, hint):
        label(self, title, TEXT, 10, True).pack(fill='x', pady=(12, 3))
        entry = tk.Entry(self, bg=CARD, fg=TEXT, insertbackground=TEXT, readonlybackground=EDGE,
                         width=48, font=('Segoe UI', 11), relief='flat')
        entry.insert(0, default)
        entry.pack(fill='x', ipady=5)
        label(self, hint, DIM, 9).pack(fill='x', pady=(3, 0))
        return entry

    def submit(self):
        try:
            user = manager.profiles.identifier(self.name.get().strip())
            if not self.row and user in self.panel.rows:
                raise ValueError('User already exists. Select the user and choose Regenerate.')
            args = limits(self.limit.get().strip(), self.day.get().strip())
            args['max_links'] = int(self.links.get())
        except ValueError as exc:
            self.error.configure(text=str(exc))
            return
        if args['expires'] and args['expires'] < datetime.now(timezone.utc).date().isoformat():
            if not messagebox.askyesno('Expired date', 'This date blocks access immediately. Continue?',
                                       default='no', parent=self):
                return
        if self.row and self.row['online'] and args['max_links'] < self.row.get('max_links', 8):
            if not messagebox.askyesno('Lower link limit', 'Sessions above the new limit will disconnect. Continue?',
                                       default='no', parent=self):
                return
        self.destroy()
        self.panel.run('edit' if self.row else 'add', self.row, user=user, **args)


class Panel:
    def __init__(self, root, client):
        self.root, self.client = root, client
        self.busy = False
        self.rows = {}
        self.replies = queue.Queue()
        self.fresh = False
        self.auto = tk.BooleanVar(value=True)
        self.editor = None
        root.configure(bg=BG)
        root.title('LinkFusion  |  User management')
        root.minsize(910, 520)
        root.geometry('1040x620')
        root.iconbitmap(default=str(manager.BASE/'client'/'LinkFusion.ico'))
        outer = tk.Frame(root, bg=BG, padx=22, pady=16)
        outer.pack(fill='both', expand=True)
        head = tk.Frame(outer, bg=BG)
        head.pack(fill='x')
        self.logo = tk.PhotoImage(file=str(manager.BASE/'client'/'LinkFusion.png'))
        tk.Label(head, image=self.logo, bg=BG).pack(side='left', padx=(0, 10))
        label(head, 'LinkFusion', TEXT, 16, True).pack(side='left')
        label(head, ' /  Admin', MINT, 14).pack(side='left')
        self.add = button(head, '+  Add user', lambda: self.open_editor(None), MINT, BG)
        self.add.pack(side='right')
        self.refresh = button(head, 'Refresh', lambda: self.run('list'))
        self.refresh.pack(side='right', padx=10)
        tk.Checkbutton(head, text='Auto refresh · 20 s', variable=self.auto, font=('Segoe UI', 9),
                       bg=BG, fg=DIM, activeforeground=TEXT, activebackground=BG,
                       selectcolor=CARD).pack(side='right', padx=4)
        line = tk.Frame(outer, bg=BG)
        line.pack(fill='x', pady=(14, 8))
        label(line, client.label.title()+'   /   User access', TEXT, 13, True).pack(side='left')
        self.summary = label(line, '', DIM)
        self.summary.pack(side='right')
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('Treeview', background=CARD, fieldbackground=CARD, foreground=TEXT,
                        rowheight=36, borderwidth=0, font=('Segoe UI', 10))
        style.map('Treeview', background=[('selected', '#26486a')], foreground=[('selected', TEXT)])
        style.configure('Treeview.Heading', background=EDGE, foreground=DIM, relief='flat',
                        padding=7, font=('Segoe UI', 9, 'bold'))
        style.map('Treeview.Heading', background=[('active', EDGE)])
        listing = tk.Frame(outer, bg=CARD)
        listing.pack(fill='both', expand=True)
        cols = ('User', 'Status', 'Mode', 'Max links', 'Used', 'Limit', 'Valid through (UTC)')
        self.tree = ttk.Treeview(listing, columns=cols, show='headings', selectmode='browse', height=7)
        for col, width in zip(cols, (155, 116, 113, 90, 103, 103, 164)):
            self.tree.heading(col, text=col, anchor='w')
            self.tree.column(col, width=width, minwidth=80)
        for status, color in [('Online', MINT), ('Revoked', RED), ('Expired', GOLD), ('Limit reached', GOLD)]:
            self.tree.tag_configure(status, foreground=color)
        bar = ttk.Scrollbar(listing, command=self.tree.yview)
        bar.pack(side='right', fill='y')
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side='left', fill='both', expand=True)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.sync())
        detail = tk.Frame(outer, bg=CARD, padx=14, pady=10)
        detail.pack(fill='x', pady=(10, 0))
        self.stats = label(detail, '', TEXT, 11, True)
        self.stats.pack(fill='x')
        self.gauge = tk.Canvas(detail, bg=EDGE, height=5, borderwidth=0, highlightthickness=0)
        self.gauge.pack(fill='x', pady=8)
        self.gauge.bind('<Configure>', lambda e: self.sync())
        self.hint = label(detail, '', DIM, 9)
        self.hint.pack(fill='x')
        actions = tk.Frame(outer, bg=BG)
        actions.pack(fill='x', pady=(12, 8))
        self.buttons = {}
        for title, action in [('Copy config', self.copy), ('Export JSON', self.export),
                              ('Edit limits', lambda: self.open_editor(self.selected())),
                              ('Regenerate', lambda: self.confirm('rotate')),
                              ('Revoke', lambda: self.confirm('revoke'))]:
            b = button(actions, title, action, CARD, RED if title == 'Revoke' else SKY if title == 'Copy config' else TEXT)
            b.pack(side='right' if title == 'Revoke' else 'left', padx=(0, 7))
            self.buttons[title] = b
        self.status = label(outer, '', DIM, 9)
        self.status.pack(fill='x')
        self.run('list')
        root.after(100, self.poll)
        root.after(20000, self.refresh_if_idle)
        root.protocol('WM_DELETE_WINDOW', self.close)

    def close(self):
        if self.busy:
            self.status.configure(text='Waiting for the current SSH request to finish before closing…')
            self.auto.set(False)
            self.root.after(250, self.close)
        else:
            self.root.destroy()

    def refresh_if_idle(self):
        if self.auto.get() and not self.busy and self.root.grab_current() is None:
            self.run('list')
        self.root.after(20000, self.refresh_if_idle)

    def selected(self):
        return self.rows.get(next(iter(self.tree.selection()), None))

    def open_editor(self, row):
        self.editor = Editor(self, row)

    def sync(self):
        row = self.selected()
        ready = self.fresh and not self.busy
        active = row and not row['revoked']
        exportable = active and self.client.available(row)
        self.add.config(state='normal' if ready else 'disabled')
        self.refresh.config(state='disabled' if self.busy else 'normal')
        for title, enabled in [('Revoke', active), ('Edit limits', active), ('Regenerate', row),
                               ('Copy config', exportable), ('Export JSON', exportable)]:
            self.buttons[title].config(state='normal' if ready and enabled else 'disabled')
        self.gauge.delete('all')
        if not row:
            self.stats.config(text='Select a user' if self.rows else 'No user selected')
            self.hint.config(text='Add a user to issue a personal config.' if self.fresh else 'Waiting for verified relay data.')
            return
        used = row['upload']+row['download']
        budget = row['limit']
        left = size(max(0, budget-used))+' remaining' if budget else 'Unlimited'
        self.stats.config(text=f"{row['user']}     ↓  {size(row['download'])}     ↑  {size(row['upload'])}     ·     {left}")
        if budget:
            ratio = min(1, used/budget)
            self.gauge.create_rectangle(0, 0, self.gauge.winfo_width()*ratio, 5, outline='',
                                        fill=GOLD if ratio >= .9 else MINT)
        hint = 'Total tunnel traffic includes packet overhead. Regenerating keeps usage and limits.'
        if row['revoked']:
            hint = 'Access revoked. Regenerate to issue a new credential and restore this user.'
        elif not exportable:
            hint = 'No matching private config on this PC. Regenerate replaces the current keys.'
        self.hint.configure(text=hint)

    def run(self, action, row=None, **args):
        if self.busy:
            return
        self.busy = True
        self.sync()
        self.status.config(text='Reading relay…' if action == 'list' else 'Updating relay…', fg=DIM)
        def worker():
            try:
                result = self.client.change(action, row, **args)
            except Exception as exc:
                result = exc
            self.replies.put((action, args.get('user') or (row and row['user']), result))
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            action, user, result = self.replies.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            self.fresh = not isinstance(result, Exception)
            if not self.fresh:
                self.status.configure(text='Refresh required  ·  '+str(result)[:115], fg=RED)
                self.summary.configure(text='No current status', fg=RED)
                self.tree.delete(*self.tree.get_children())
                self.rows = {}
                self.auto.set(False)
            else:
                user = user or next(iter(self.tree.selection()), None)
                self.rows = {r['user']:r for r in result}
                for key in self.tree.get_children():
                    if key not in self.rows:
                        self.tree.delete(key)
                for key, row in self.rows.items():
                    values = (key, row['status'], ' + '.join(row['online']) or '—',
                              row.get('max_links', '—'),
                              size(row['download']+row['upload']), size(row['limit']) if row['limit'] else 'Unlimited',
                              row['expires'] or '—')
                    props = dict(values=values, tags=(row['status'],))
                    if self.tree.exists(key):
                        self.tree.item(key, **props)
                    else:
                        self.tree.insert('', 'end', iid=key, **props)
                if self.rows:
                    selected = user if user in self.rows else next(iter(self.rows))
                    self.tree.selection_set(selected)
                    self.tree.see(selected)
                count = sum(r['status']=='Online' for r in result)
                total = '1 user' if len(result) == 1 else f'{len(result)} users'
                self.summary.configure(text=f'{total}   ·   {count} online   ·   {datetime.now():%H:%M:%S}', fg=DIM)
                msg = {'list':'Relay up to date', 'rotate':'Old keys invalidated. Share the new config.',
                       'edit':'Limits updated', 'add':'User created. Copy the config or export JSON.',
                       'revoke':'Access revoked for both transports'}[action]
                self.status.configure(text=msg, fg=MINT)
            self.sync()
        self.root.after(100, self.poll)

    def confirm(self, action):
        row = self.selected()
        title = 'Revoke access' if action == 'revoke' else 'Regenerate config'
        body = ('Block UDP and MPTCP and end this user’s sessions?' if action == 'revoke' else
                'Issue fresh keys and invalidate every prior copy? This also restores revoked access. Usage and limits stay in place.')
        if messagebox.askyesno(title, row['user']+'\n\n'+body, parent=self.root, default='no'):
            self.run(action, row)

    def copy(self):
        if messagebox.askyesno('Copy private config', 'Copy this user’s private credentials to the clipboard? '
                               'Anyone with the text can use this tunnel. Avoid synced clipboard history.',
                               parent=self.root, default='no'):
            try:
                text = self.client.text(self.selected())
                self.root.clipboard_clear()
                self.root.clipboard_append(text)
                self.status.configure(text='Private config copied. Share it only with this user.', fg=GOLD)
            except (OSError, ValueError, tk.TclError) as error:
                messagebox.showerror('Cannot copy', str(error), parent=self.root)

    def export(self):
        row = self.selected()
        dest = filedialog.askdirectory(parent=self.root, title='Create a private config folder for '+row['user'])
        if dest:
            try:
                file = self.client.export(row, Path(dest))
                messagebox.showinfo('Private config saved', str(file), parent=self.root)
            except (OSError, ValueError) as error:
                messagebox.showerror('Cannot export', str(error), parent=self.root)


if __name__ == '__main__':
    root = tk.Tk()
    root.withdraw()
    try:
        Panel(root, manager.Manager())
    except (OSError, ValueError) as exc:
        messagebox.showerror('LinkFusion Admin', 'Check the local administrator setup.\n'+str(exc), parent=root)
    else:
        root.deiconify()
        root.mainloop()
