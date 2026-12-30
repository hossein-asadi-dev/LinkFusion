"""Session-only Wi-Fi sharing controls. The transport owns the hotspot."""
from io import BytesIO
import secrets
import tkinter as tk
from tkinter import ttk

from hotspot_proxy import WebProxy, pair

BG, CARD, TEXT, MUTED = '#0b1322', '#142239', '#f3f8ff', '#a3b6d2'
MINT, GOLD = '#48e2bc', '#ffce79'
ERRORS = {
    'B': 'Windows is already sharing a connection. Stop that share first.',
    'U': 'This PC needs Wi-Fi hotspot support and Windows 11 24H2 or newer.',
    'T': 'Windows could not find the active Full Tunnel. Try again shortly.',
    'I': 'Could not check Windows Internet Connection Sharing.',
    'F': 'Windows could not start the hotspot. Check Wi-Fi and try again.',
    'M': 'The shared connection or Internet route does not match LinkFusion.',
    'N': 'Windows did not bring up a Wi-Fi Direct adapter.',
    'G': 'Windows did not assign the hotspot an IPv4 address.',
    'R': 'Another adapter was selected for sharing. Sharing stopped.',
    'V': 'Could not verify the temporary Wi-Fi session.',
    'L': 'Windows stopped the hotspot or changed its state. Check Mobile hotspot before restarting.',
    'K': 'Windows changed the hotspot credentials. Check Mobile hotspot and turn it off before restarting.',
    'X': 'Could not confirm shutdown. Check Windows Mobile hotspot now.',
    'E': 'Hotspot control unavailable. Check Windows Mobile hotspot.',
}


def wifi_png(ssid, password):
    """Render a standard WPA join code in memory, without a remote QR service."""
    import segno
    from segno.helpers import make_wifi_data

    payload = make_wifi_data(ssid=ssid, password=password, security='WPA')
    code = segno.make_qr(payload, error='m')
    image = BytesIO()
    code.save(image, kind='png', scale=6, border=4)
    return image.getvalue()


def volume(size):
    if size is None:
        return '—'
    for unit, scale in (('GB', 1e9), ('MB', 1e6), ('KB', 1e3)):
        if size >= scale:
            return f'{size/scale:.2f} {unit}'
    return f'{int(size)} B'


def device_values(row):
    def speed(key):
        value = row.get(key)
        if value is None:
            return '—'
        return '<0.01' if 0 < value < .01 else f'{value:.2f}'

    down, up = row.get('down'), row.get('up')
    total = None if down is None or up is None else down + up
    return (row.get('name') or 'Device '+row['mac'][-5:], row.get('ip') or '—',
            speed('rx'), speed('tx'), volume(down), volume(up), volume(total))


class DeviceTable(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill='x', pady=(10, 5))
        tk.Label(bar, text='CONNECTED DEVICES', fg=MUTED, bg=BG,
                 font=('Segoe UI', 9, 'bold')).pack(side='left')
        tk.Label(bar, text='Traffic this session', fg=MUTED, bg=BG).pack(side='right')
        columns = ('Device', 'Address', '↓ Mbps', '↑ Mbps', 'Received', 'Sent', 'Total')
        frame = tk.Frame(self, bg=BG)
        frame.pack(fill='x')
        self.tree = ttk.Treeview(frame, show='headings', columns=columns, height=3,
                                 selectmode='browse')
        for index, (name, width) in enumerate(zip(columns, (150, 117, 78, 78, 92, 92, 96))):
            anchor = 'w' if index < 2 else 'center'
            self.tree.heading(name, text=name, anchor=anchor)
            self.tree.column(name, anchor=anchor, width=width, minwidth=60)
        scroll = ttk.Scrollbar(frame, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.tag_configure('meter', foreground=MINT)
        self.tree.tag_configure('estimate', foreground=GOLD)
        self.tree.tag_configure('pending', foreground=MUTED)
        scroll.pack(side='right', fill='y')
        self.tree.pack(side='left', fill='x', expand=True)
        self.detail = tk.Label(self, bg=BG, fg=TEXT, anchor='w', font=('Segoe UI', 9))
        self.detail.pack(fill='x', pady=(5, 0))
        self.help = tk.Label(self, bg=BG, fg=MUTED, anchor='w', font=('Segoe UI', 9))
        self.help.pack(fill='x')
        self.tree.bind('<<TreeviewSelect>>', self.select)
        self.rows = {}

    def select(self, event=None):
        row = self.rows.get(next(iter(self.tree.selection()), None))
        if not row and len(self.rows) == 1:
            row = next(iter(self.rows.values()))
        info = 'Select a device for its full name and MAC address.' if self.rows else ''
        if row:
            info = f"{row.get('name') or 'Unnamed device'}   ·   {row['mac'].upper()}"
            if 'probes' in row:
                dns, replies, syn, ack = row['probes']
                info += f'   ·   IPv4 DNS queries / replies   {dns} / {replies}   ·   TCP 443 SYN / SYN-ACK   {syn} / {ack}'
        self.detail.config(text=info)

    def update_rows(self, report, count):
        rows = {r['mac']: r for r in report.get('rows', [])}
        for key in self.tree.get_children():
            if key not in rows:
                self.tree.delete(key)
        for key, row in rows.items():
            tag = 'estimate' if row.get('estimate') else 'meter' if 'down' in row else 'pending'
            if not self.tree.exists(key):
                self.tree.insert('', 'end', iid=key)
            self.tree.item(key, values=device_values(row), tags=(tag,))
        self.rows = rows
        self.select()
        if not count:
            message = 'Waiting for a device to join…'
        elif len(rows) != count:
            message = 'Waiting for Windows to report the connected devices…'
        elif report.get('missing'):
            message = '—  Per-device counters unavailable or waiting for traffic. Shared totals are never split.'
        elif report.get('estimated'):
            message = 'Estimated from the hotspot adapter while one device is connected.'
        elif report.get('partial'):
            message = 'Some packets were missed. Usage is approximate.'
        else:
            message = 'Rates are measured at the hotspot. Received and sent are from the device’s perspective.'
        self.help.config(text=message, fg=GOLD if count and any(report.get(k) for k in
                         ('estimated', 'missing', 'partial')) else MUTED)


class Sharing:
    def __init__(self, parent, toolbar, connection):
        self.parent = parent
        self.connection = connection
        self.dialog = None
        self.key = None
        self.qr_image = None
        self.report = {}
        self.proxy = None
        self.state = 'O'
        self.button = tk.Button(toolbar, text='Wi-Fi Hotspot', command=self.open,
                                relief='flat', bg=CARD, fg=TEXT, padx=13, pady=7)
        self.button.pack(side='right')

    def open(self):
        if self.dialog is not None:
            self.dialog.deiconify()
            self.dialog.lift()
            return
        win = self.dialog = tk.Toplevel(self.parent, bg=BG, padx=20, pady=18)
        win.title('LinkFusion  |  Wi-Fi Hotspot')
        win.resizable(False, False)
        win.transient(self.parent)
        win.protocol('WM_DELETE_WINDOW', self.hide)
        top = tk.Frame(win, bg=BG)
        top.pack(fill='x')
        tk.Label(top, text='Wi-Fi Hotspot', bg=BG, fg=TEXT,
                 font=('Segoe UI', 15, 'bold')).pack(side='left')
        self.badge = tk.Label(top, bg=BG, font=('Segoe UI', 10, 'bold'))
        self.badge.pack(side='right')
        self.note = tk.Label(win, bg=BG, fg=MUTED, anchor='w', justify='left',
                             wraplength=415, width=55, height=3)
        self.note.pack(fill='x', pady=(3, 10))
        panel = tk.Frame(win, bg=CARD, padx=12, pady=12)
        panel.pack(fill='x')
        self.name = tk.StringVar(win)
        self.password = tk.StringVar(win)
        for i, (caption, field) in enumerate((('Network', self.name), ('Password', self.password))):
            tk.Label(panel, text=caption, bg=CARD, fg=MUTED).grid(row=i, column=0, sticky='w', pady=6)
            entry = tk.Entry(panel, textvariable=field, state='readonly', readonlybackground=CARD,
                             fg=TEXT, relief='flat', width=26, font=('Consolas', 11))
            entry.grid(row=i, column=1, padx=12, sticky='w')
        self.secret = entry
        self.qr_button = tk.Button(panel, command=self.toggle_qr, text='Show QR',
                                   relief='flat', bg=BG, fg=MINT, width=9)
        self.qr_button.grid(row=0, column=2)
        self.reveal = tk.Button(panel, command=self.toggle, relief='flat', bg=BG, fg=MINT, width=9)
        self.reveal.grid(row=1, column=2)
        self.qr_panel = tk.Frame(panel, bg=CARD)
        self.qr_view = tk.Label(self.qr_panel, bg='white', borderwidth=0, highlightthickness=0)
        self.qr_view.pack(pady=(8, 6))
        tk.Label(self.qr_panel, text='Scan with your camera to join Wi-Fi',
                 bg=CARD, fg=TEXT, font=('Segoe UI', 10, 'bold')).pack()
        tk.Label(self.qr_panel, text='Anyone who can scan this code can join.',
                 bg=CARD, fg=MUTED, font=('Segoe UI', 9)).pack()
        tk.Label(win, text='A new password is created each time. Disconnect ends sharing.',
                 bg=BG, fg=MUTED, font=('Segoe UI', 9)).pack(anchor='w', pady=12)
        self.table = DeviceTable(win)
        controls = tk.Frame(self.table, bg=BG)
        controls.pack(fill='x', pady=(6, 0))
        self.web = tk.Button(controls, text='Enable web proxy', command=self.toggle_web,
                             bg=CARD, fg=MINT, relief='flat', padx=8)
        self.web.pack(side='left')
        self.web_note = tk.Label(controls, fg=MUTED, bg=BG, anchor='w')
        self.web_note.pack(side='left', padx=8)
        self.web_counts = tk.Label(self.table, fg=MUTED, bg=BG, anchor='w')
        self.table.tree.bind('<<TreeviewSelect>>', self.web_status, add='+')
        self.action = tk.Button(win, relief='flat', command=self.click, pady=8,
                                font=('Segoe UI', 10, 'bold'), fg=BG)
        self.action.pack(fill='x')
        self.render()

    def selected(self):
        rows = self.table.rows
        if len(rows) == 1:
            return next(iter(rows.values()))
        return rows.get(next(iter(self.table.tree.selection()), None))

    def web_status(self, event=None):
        if not self.dialog:
            return
        row = self.selected()
        if self.proxy:
            proxy = self.proxy
            self.web.config(text='Stop web proxy', state='normal', fg=GOLD)
            note = (f'{proxy.peer}    ·    Wi-Fi proxy   {proxy.gateway}   Port {proxy.port}'
                    f'    ·    Test on device   http://{proxy.gateway}:{proxy.port}/')
            stats = proxy.stats
            self.web_counts.config(text=(
                f'HTTPS with data   {stats.answered}/{stats.https}    ·    HTTP replies   {stats.http}'
                f'    ·    Errors   {stats.failed}    ·    ↓ {volume(stats.down)}   ↑ {volume(stats.up)}'
                f'    ·    Cloudflare   {stats.trace}'
                + (f'    ·    Busy {stats.busy} / retried {stats.retried}' if stats.busy else '')),
                wraplength=705, justify='left')
            self.web_counts.pack(fill='x', pady=(4, 0))
        else:
            self.web_counts.pack_forget()
            available = row and pair(self.report.get('gateway'), row.get('ip'))
            self.web.config(text='Enable web proxy', state='normal' if available else 'disabled', fg=MINT)
            note = ('Optional web proxy for '+row['ip']+' if websites do not open.'
                    if available else 'Select a device with an IPv4 address to enable the optional web proxy.')
        self.web_note.config(text=note, fg=MINT if self.proxy else MUTED)

    def toggle_web(self):
        if self.proxy:
            self.proxy.close()
            self.proxy = None
        else:
            row = self.selected()
            if not (row and self.connection() and self.key and self.state.isdigit()):
                return
            try:
                self.proxy = WebProxy(self.report.get('gateway'), row.get('ip'), row['mac'])
            except (OSError, ValueError, RuntimeError):
                self.web_note.config(text='Cannot start the proxy on this hotspot address.', fg=GOLD)
                return
        self.web_status()

    def toggle(self):
        masked = bool(self.secret['show'])
        self.secret.config(show='' if masked else '*')
        self.reveal.config(text='Hide' if masked else 'Show')

    def clear_qr(self):
        self.qr_panel.grid_remove()
        self.qr_view.config(image='')
        self.qr_image = None
        self.qr_button.config(text='Show QR')
        if self.state.isdigit() and self.key and self.connection():
            self.table.pack(before=self.action, fill='x', pady=(0, 10))

    def toggle_qr(self):
        if self.qr_image is not None:
            self.clear_qr()
            return
        if not (self.key and self.state.isdigit() and self.connection()):
            return
        try:
            png = wifi_png(self.name.get(), self.password.get())
            self.qr_image = tk.PhotoImage(master=self.dialog, data=png, format='png')
        except (ImportError, tk.TclError, ValueError):
            self.note.config(text='QR unavailable. Run Setup.cmd or join using the password.', fg=GOLD)
            return
        self.table.pack_forget()
        self.qr_view.config(image=self.qr_image)
        self.qr_panel.grid(row=2, column=0, columnspan=3, pady=(4, 0))
        self.qr_button.config(text='Hide QR')

    def hide(self):
        self.clear_qr()
        self.password.set('')
        self.dialog.destroy()
        self.dialog = None

    def click(self):
        proc = self.connection()
        if not proc or self.state == 'Q':
            return
        if self.state.isdigit() or self.state == 'W':
            command, state = b'J', 'Q'
        else:
            self.key = secrets.token_hex(16)
            command, state = b'H'+self.key.encode('ascii'), 'W'
        try:
            proc.stdin.write(command)
            proc.stdin.flush()
        except (OSError, ValueError):
            state = 'E'
        self.update(state)

    def devices(self, report):
        if not self.state.isdigit() or not self.key:
            return
        if self.proxy and not self.proxy.refresh(report):
            self.proxy = None
        self.report = report
        if self.dialog is not None:
            self.table.update_rows(report, int(self.state))
            self.web_status()

    def update(self, code):
        if code not in ERRORS and (len(code) != 1 or code not in 'OWQ0123456789'):
            code = 'E'
        if self.state == 'Q' and (code.isdigit() or code == 'W'):
            return
        if self.state != code:
            self.report = {}
            if self.proxy:
                self.proxy.close()
                self.proxy = None
        self.state = code
        if not code.isdigit() and code != 'W':
            self.key = None
        self.render()

    def render(self):
        proc = self.connection()
        active = self.state.isdigit() and self.key is not None and proc is not None
        busy = self.state in ('W', 'Q')
        error = ERRORS.get(self.state)
        caption = ('Hotspot  ·  '+self.state if active else 'Hotspot…' if busy
                   else 'Check hotspot' if error else 'Wi-Fi Hotspot')
        self.button.config(text=caption, bg=MINT if active else CARD,
                           fg=BG if active else GOLD if error else TEXT)
        if self.dialog is None:
            return
        if active:
            note = 'Join this network on your other device. Check internet access on that device.'
            badge = 'ON  ·  '+self.state+' connected'
        elif busy:
            note = 'Waiting for Windows to confirm the change…'
            badge = 'STARTING' if self.state == 'W' else 'STOPPING'
        else:
            badge = 'OFF' if not error else 'CHECK'
            note = error or ('Share this Full Tunnel over Wi-Fi. Windows chooses the band.'
                             if proc else 'Select UDP or MPTCP, enable Route Windows traffic and Full Tunnel, then click Connect / Apply.')
        self.badge.config(text=badge, fg=MINT if active else GOLD if error else MUTED)
        self.note.config(text=note, fg=GOLD if error else MUTED)
        if not active:
            self.clear_qr()
            self.table.update_rows({}, 0)
            self.table.pack_forget()
        elif self.qr_image is None:
            self.table.pack(before=self.action, fill='x', pady=(0, 10))
        if active:
            self.table.update_rows(self.report, int(self.state))
            self.web_status()
        self.qr_button.config(state='normal' if active else 'disabled')
        self.name.set('LinkFusion-'+self.key[:8] if active else '—')
        self.password.set(self.key[8:] if active else '')
        self.secret.config(show='*')
        self.reveal.config(text='Show', state='normal' if active else 'disabled')
        stop = active or self.state == 'W'
        self.action.config(text='Stop sharing' if stop else 'Start sharing',
                           state='normal' if proc and self.state != 'Q' else 'disabled',
                           bg=GOLD if stop else MINT)
