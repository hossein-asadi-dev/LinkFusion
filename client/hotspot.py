"""Session-only Wi-Fi sharing controls. The transport owns the hotspot."""
from io import BytesIO
import secrets
import tkinter as tk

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
    'L': 'The hotspot stopped or the network changed. Check Windows settings.',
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


class Sharing:
    def __init__(self, parent, toolbar, connection):
        self.parent = parent
        self.connection = connection
        self.dialog = None
        self.key = None
        self.qr_image = None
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
        self.action = tk.Button(win, relief='flat', command=self.click, pady=8,
                                font=('Segoe UI', 10, 'bold'), fg=BG)
        self.action.pack(fill='x')
        self.render()

    def toggle(self):
        masked = bool(self.secret['show'])
        self.secret.config(show='' if masked else '*')
        self.reveal.config(text='Hide' if masked else 'Show')

    def clear_qr(self):
        self.qr_panel.grid_remove()
        self.qr_view.config(image='')
        self.qr_image = None
        self.qr_button.config(text='Show QR')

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

    def update(self, code):
        if code not in ERRORS and (len(code) != 1 or code not in 'OWQ0123456789'):
            code = 'E'
        if self.state == 'Q' and (code.isdigit() or code == 'W'):
            return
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
            note = 'Join this network on your other device. Traffic uses the connected Full Tunnel.'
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
        self.qr_button.config(state='normal' if active else 'disabled')
        self.name.set('LinkFusion-'+self.key[:8] if active else '—')
        self.password.set(self.key[8:] if active else '')
        self.secret.config(show='*')
        self.reveal.config(text='Show', state='normal' if active else 'disabled')
        stop = active or self.state == 'W'
        self.action.config(text='Stop sharing' if stop else 'Start sharing',
                           state='normal' if proc and self.state != 'Q' else 'disabled',
                           bg=GOLD if stop else MINT)
