"""Consumer dashboard layout, traffic graph and per-link presentation."""
import math
import tkinter as tk
from tkinter import ttk

from client_theme import BG, CARD, EDGE, TEXT, MUTED, DOWN, UP, STRONG, FACE, GOLD, scroll_set


class Workspace(tk.Canvas):
    """Keep the controls reachable on short displays and after manual resizing."""
    def __init__(self, parent):
        frame = tk.Frame(parent, bg=BG)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        super().__init__(frame, bg=BG, highlightthickness=0, width=1050, height=595)
        self.grid(row=0, column=0, sticky='nsew')
        bar = ttk.Scrollbar(frame, orient='vertical', command=self.yview)
        bar.grid(row=0, column=1, sticky='ns')
        self.configure(yscrollcommand=scroll_set(bar))
        self.panel = tk.Frame(self, bg=BG, padx=20, pady=8)
        self.window = self.create_window(0, 0, window=self.panel, anchor='nw')
        self.panel.bind('<Configure>', self.layout)
        self.bind('<Configure>', self.layout)
        parent.bind('<MouseWheel>', self.wheel, add='+')
        parent.bind('<FocusIn>', self.reveal, add='+')

    def layout(self, event):
        if event.widget is self:
            self.itemconfigure(self.window, width=event.width)
        height = self.panel.winfo_reqheight()
        self.configure(scrollregion=(0, 0, self.winfo_width(), height))
        if hasattr(self, 'tree'):
            # Size the window for two links. Give additional rows any spare height.
            row = int(ttk.Style(self).lookup('Links.Treeview', 'rowheight'))
            base = height - (int(self.tree['height'])-2)*row
            rows = 2 + max(0, (self.winfo_height()-base)//row)
            if int(self.tree['height']) != rows:
                self.tree.configure(height=rows)
            target = min(base, self.winfo_screenheight()-160)
            if int(self['height']) != target:
                self.configure(height=target)

    def wheel(self, event):
        if not isinstance(event.widget, (ttk.Treeview, ttk.Combobox, ttk.Spinbox, ttk.Scrollbar)):
            self.yview_scroll(-1 if event.delta > 0 else 1, 'units')

    def reveal(self, event):
        widget = event.widget
        if not str(widget).startswith(str(self.panel)+'.'):
            return
        y = widget.winfo_rooty()-self.winfo_rooty()
        overflow = y+widget.winfo_height()-self.winfo_height()
        if y < 0 or overflow > 0:
            self.yview_moveto((self.canvasy(0)+(y if y < 0 else overflow))/self.panel.winfo_height())


def metrics(parent):
    strip = tk.Frame(parent, bg=CARD, padx=4, pady=10)
    strip.pack(fill='x')
    values, last = [], []
    for i, (direction, unit, color) in enumerate((
            ('↓   Download', 'Mbps', DOWN), ('↑   Upload', 'Mbps', UP), ('Lowest ping', 'ms', TEXT))):
        strip.columnconfigure(i, weight=1, uniform='metric')
        cell = tk.Frame(strip, bg=CARD, padx=16)
        cell.grid(row=0, column=i, sticky='ew')
        if i:
            tk.Frame(strip, bg=EDGE, width=1).grid(row=0, column=i, sticky='nsw', pady=6)
        tk.Label(cell, text=direction, font=(STRONG, 11), bg=CARD,
                 fg=color).pack(anchor='w')
        line = tk.Frame(cell, bg=CARD)
        line.pack(fill='x')
        rate = tk.Label(line, text='—', bg=CARD, fg=TEXT, font=(STRONG, 24), pady=0)
        rate.pack(side='left')
        values.append(rate)
        tk.Label(line, text=unit, bg=CARD, fg=MUTED, font=(FACE, 10)).pack(side='left', anchor='s', padx=4, pady=5)
        note = tk.Label(cell, text='Last combined test   —' if i < 2 else 'Across active links',
                        bg=CARD, fg=MUTED, font=(FACE, 9))
        note.pack(anchor='w')
        if i < 2:
            last.append(note)
        else:
            ping_note = note
    return values, last, ping_note


class TrafficGraph(tk.Canvas):
    def __init__(self, parent, samples):
        super().__init__(parent, height=134, width=600, bg=CARD, highlightthickness=0)
        self.peak = tk.StringVar(self)
        self.samples = samples
        self.pointer = None
        self.bind('<Configure>', self.draw)
        self.bind('<Motion>', self.inspect)
        self.bind('<Leave>', self.clear)

    def clear(self, event):
        self.pointer = None
        self.delete('cursor')

    def inspect(self, event):
        self.pointer = event.x
        self.cursor()

    def cursor(self):
        self.delete('cursor')
        if not self.samples or self.pointer is None or not hasattr(self, 'step'):
            return
        index = round((self.right-self.pointer)/self.step)
        if not 0 <= index < len(self.samples):
            return
        x = self.right-index*self.step
        down, up = self.samples[-1-index]
        self.create_line(x, 6, x, self.bottom, fill=MUTED, dash=(3, 3), tags='cursor')
        for rate, color in ((down, DOWN), (up, UP)):
            self.dot(x, self.y(rate), color, 'cursor')
        age = f'{index}s ago' if index else 'Now'
        text = f'{age}     ↓ {down:.2f}     ↑ {up:.2f} Mbps'
        anchor, dx = ('e', -12) if x > self.right/2 else ('w', 12)
        label = self.create_text(x+dx, 20, anchor=anchor, text=text, fill=TEXT,
                                 font=(STRONG, 9), tags='cursor')
        a, b, c, d = self.bbox(label)
        box = self.create_rectangle(a-7, b-5, c+7, d+5, fill=BG, outline=EDGE, tags='cursor')
        self.tag_lower(box, label)

    def y(self, rate):
        return self.bottom-(self.bottom-8)*rate/self.scale

    def dot(self, x, y, color, tag):
        self.create_oval(x-3, y-3, x+3, y+3, fill=color, outline=CARD, tags=tag)

    def draw(self, *_):
        self.delete('all')
        self.right = max(80, self.winfo_width()-20)
        self.bottom = max(32, self.winfo_height()-26)
        self.step = (self.right-54)/59
        peak = max((rate for pair in self.samples for rate in pair if math.isfinite(rate)), default=0)
        this_peak = f'Peak   {peak:.2f} Mbps' if self.samples else ''
        if self.peak.get() != this_peak:
            self.peak.set(this_peak)
        # A rounded scale keeps the labels readable when traffic changes slightly.
        self.scale = max(1, peak*1.04)
        quantum = 10 ** math.floor(math.log10(self.scale))
        self.scale = math.ceil(self.scale / quantum) * quantum
        step = self.scale/4
        for i in range(5):
            y = self.y(i*step)
            self.create_line(54, y, self.right, y, fill=EDGE if not i else '#203046')
            if self.samples:
                self.create_text(45, y, text=f'{i*step:g}', font=(FACE, 8), fill=MUTED, anchor='e')
        for i in range(5):
            x = 54+i*(self.right-54)/4
            if 0 < i < 4:
                self.create_line(x, 8, x, self.bottom, fill='#1e2c40', dash=(2, 4))
            self.create_text(x, self.bottom+13, anchor=('w' if not i else 'e' if i == 4 else 'center'),
                             text=f'{60-i*15}s' if i < 4 else 'Now', font=(FACE, 9), fill=MUTED)
        if not self.samples:
            self.create_text((self.right+20)/2, self.bottom/2+4, text='Live traffic will appear here',
                             fill=MUTED, font=(FACE, 10))
            return
        lines = []
        for i, tint in enumerate(('#123439', '#182f4b')):
            points = [(self.right-(len(self.samples)-1-j)*self.step, self.y(row[i]))
                      for j, row in enumerate(self.samples)]
            lines.append(points)
            if len(points) > 1:
                self.create_polygon((points[0][0],self.bottom), *points, (self.right,self.bottom), fill=tint)
        for points, color in zip(lines, (DOWN, UP)):
            if len(points) > 1:
                self.create_line(*points, fill=color, width=2, joinstyle='round')
            self.dot(*points[-1], color, 'latest')
        self.cursor()


class LinkTable(ttk.Treeview):
    """Tint individual cells on Tk 8.6, which only supports tags for whole rows."""
    def __init__(self, parent, **options):
        super().__init__(parent, **options)
        self.labels = {}
        self.pending = False
        for event in ('<Configure>', '<B1-Motion>', '<ButtonRelease-1>', '<<TreeviewSelect>>'):
            self.bind(event, self.redraw, add='+')

    def redraw(self, *_):
        if not self.pending:
            self.pending = True
            self.after_idle(self.paint)

    def paint(self):
        self.pending = False
        selected = set(self.selection())
        visible = set()
        for item in self.get_children():
            if not self.bbox(item):
                continue
            for col in ('state', 'dlstate', 'ulstate', 'down', 'up'):
                value = self.set(item, col)
                if value in ('—', '', '-'):
                    continue
                bounds = self.bbox(item, col)
                if not bounds:
                    continue
                x, y, w, h = bounds
                if x < 0 or x+w > self.winfo_width():
                    continue
                key = item, col
                visible.add(key)
                if key not in self.labels:
                    font = (STRONG, 11) if col in ('down', 'up') else (FACE, 10)
                    label = self.labels[key] = tk.Label(self, bd=0, font=font, cursor='hand2')
                    label.bind('<Button-1>', self.forward)
                    label.bind('<MouseWheel>', self.forward)
                color = UP if col in ('up', 'ulstate') else DOWN
                if col not in ('down', 'up') and value != 'Active':
                    color = GOLD
                label = self.labels[key]
                label.configure(text=value, fg=color, bg='#132236' if item in selected else CARD)
                label.place(x=x, y=y+1, width=w, height=h-2)
        for key in self.labels.keys()-visible:
            self.labels.pop(key).destroy()

    def forward(self, event):
        if event.type == tk.EventType.MouseWheel:
            self.event_generate('<MouseWheel>', delta=event.delta)
        else:
            self.event_generate('<Button-1>', x=event.widget.winfo_x()+event.x,
                                y=event.widget.winfo_y()+event.y)
        return 'break'


def link_table(parent):
    frame = tk.Frame(parent, bg=CARD)
    frame.pack(fill='both', expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    columns = (
        ('link', 'Adapter', 130), ('addr', 'IPv4', 124), ('state', 'Tunnel', 84),
        ('dlstate', 'Download', 99), ('ulstate', 'Upload', 91),
        ('dsample', '↓ Test', 82), ('sample', '↑ Test', 82),
        ('down', '↓ Mbps', 86), ('up', '↑ Mbps', 86), ('ping', 'Ping (ms)', 84))
    tree = LinkTable(frame, columns=[c[0] for c in columns], style='Links.Treeview',
                     show='tree headings', selectmode='none', height=2, cursor='hand2')
    tree.column('#0', width=37, minwidth=34, stretch=False)
    for name, title, width in columns:
        anchor = 'w' if name == 'link' else 'center'
        tree.heading(name, text=title, anchor=anchor)
        tree.column(name, width=width, minwidth=width-9, anchor=anchor)
    tree.grid(row=0, column=0, sticky='nsew')
    for axis, side in (('x', 'horizontal'), ('y', 'vertical')):
        scroll = ttk.Scrollbar(frame, orient=side, command=getattr(tree, axis+'view'))
        scroll.grid(row=int(axis == 'x'), column=int(axis == 'y'), sticky='ew' if axis == 'x' else 'ns')
        def scrolled(first, last, show=scroll_set(scroll)):
            show(first, last)
            tree.redraw()
        tree.configure(**{axis+'scrollcommand': scrolled})
    return tree
