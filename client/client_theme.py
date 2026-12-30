"""Shared presentation for the Windows consumer client."""
import ctypes
import sys
import tkinter as tk
from tkinter import ttk

BG = '#0a101a'
CARD = '#111c2c'
PANEL = '#172538'
FIELD = '#0c1625'
EDGE = '#293a50'
HOVER = '#243950'
TEXT = '#f1f6fc'
MUTED = '#a4b6cb'
DIM = '#74889f'
DOWN = '#4de4c1'
UP = '#78b6ff'
GOLD = '#ffcc80'
RED = '#ff919e'
ACTIVE = '#123937'
FACE = 'Segoe UI'
STRONG = 'Segoe UI Semibold'


def title_bar(event):
    win = event.widget
    if sys.platform != 'win32' or not isinstance(win, (tk.Tk, tk.Toplevel)):
        return
    try:
        # Apply the system's dark caption to this window only.
        handle = ctypes.c_void_p(int(win.wm_frame(), 0))
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 20, ctypes.byref(value), 4)
    except (AttributeError, OSError, ValueError, tk.TclError):
        pass


def check_image(parent, checked, disabled=False):
    image = tk.PhotoImage(master=parent, width=20, height=18)
    color = DIM if disabled else DOWN if checked else '#617892'
    image.put(color, to=(2, 1, 16, 17))
    image.put(color, to=(1, 2, 17, 16))
    if checked:
        for x, y in enumerate((8, 9, 10, 11, 10, 9, 8, 7, 6, 5), 4):
            image.put(BG, to=(x, y, x+2, y+2))
    else:
        image.put(FIELD, to=(2, 2, 16, 16))
    return image


def navigation(parent, glyph, caption, command=None, selected=False, menu=False):
    """Native buttons keep keyboard navigation, shortcuts and menu semantics."""
    tab = tk.Frame(parent, bg=DOWN if selected else BG)
    tab.pack(side='left', fill='y', padx=4)
    line = tk.Frame(tab, bg=BG, padx=5)
    line.pack(fill='both', expand=True, pady=(0, 2))
    color = DOWN if selected else MUTED
    icon = tk.Label(line, text=glyph, font=('Segoe MDL2 Assets', 12), fg=color, bg=BG)
    icon.pack(side='left')
    options = dict(text=caption, font=(STRONG, 10), bg=BG, fg=color, padx=5, pady=5,
                   relief='flat', activebackground=BG, activeforeground=DOWN, bd=0)
    if menu:
        button = ttk.Menubutton(line, text=caption, style='Nav.TMenubutton')
        icon.bind('<Button-1>', lambda _: button.event_generate('<Button-1>'))
    elif selected:
        button = tk.Label(line, **options)
    else:
        button = tk.Button(line, command=command, **options)
        icon.bind('<Button-1>', lambda _: button.invoke())
    if not selected:
        icon.configure(cursor='hand2')
    button.pack(side='left', fill='y')
    return button


def scroll_set(bar):
    def show(first, last):
        if float(first) <= 0 and float(last) >= 1:
            bar.grid_remove()
        else:
            bar.grid()
        bar.set(first, last)
    return show


def button_surface(root, color):
    # Nine-slice background. Tk stretches only the center and straight edges.
    tile = tk.PhotoImage(master=root, width=15, height=15)
    for y, inset in enumerate((4, 2, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 2, 4)):
        tile.put(color, to=(inset, y, 15-inset, y+1))
    root.button_tiles.append(tile)
    return tile


def install(root):
    root.configure(bg=BG)
    root.option_add('*Font', '{Segoe UI} 10')
    root.bind_all('<Map>', title_bar, add='+')
    for option, value in {
        '*Frame.background': BG, '*Label.background': BG, '*Label.foreground': TEXT,
        '*Entry.background': FIELD, '*Entry.foreground': TEXT, '*Entry.insertBackground': TEXT,
        '*Button.background': PANEL, '*Button.foreground': TEXT,
        '*Menu.background': PANEL, '*Menu.foreground': TEXT,
        '*Menu.activeBackground': HOVER, '*Menu.activeForeground': DOWN,
        '*Menu.disabledForeground': DIM, '*Menu.borderWidth': 0,
        '*TCombobox*Listbox.background': PANEL, '*TCombobox*Listbox.foreground': TEXT,
        '*TCombobox*Listbox.selectBackground': HOVER, '*TCombobox*Listbox.selectForeground': DOWN,
        '*TCombobox*Listbox.font': '{Segoe UI} 10',
        '*Button.cursor': 'hand2', '*Button.activeBackground': HOVER,
        '*Button.activeForeground': TEXT, '*Button.disabledForeground': DIM,
        '*Button.borderWidth': 0, '*Button.highlightThickness': 0,
        '*Button.font': '{Segoe UI Semibold} 10',
    }.items():
        root.option_add(option, value)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', background=BG, foreground=TEXT, font=(FACE, 10),
                    bordercolor=EDGE, lightcolor=EDGE, darkcolor=EDGE, troughcolor=FIELD,
                    focuscolor=UP, selectbackground=HOVER, selectforeground=TEXT)
    root.button_tiles = []
    for name, fill, ink, hover in (
            ('TButton', PANEL, TEXT, HOVER), ('TMenubutton', PANEL, TEXT, HOVER),
            ('Primary.TButton', DOWN, BG, '#7cebd2'), ('Danger.TButton', PANEL, RED, '#422634'),
            ('Compact.TButton', PANEL, TEXT, HOVER)):
        if name.endswith('TButton'):
            element = name+'.surface'
            style.element_create(element, 'image', button_surface(root, fill),
                                 ('disabled', button_surface(root, CARD)),
                                 ('pressed', button_surface(root, EDGE)),
                                 ('active', button_surface(root, hover)), border=6, padding=0)
            style.layout(name, [(element, {'sticky': 'nswe', 'children': [
                ('Button.padding', {'sticky': 'nswe', 'children': [
                    ('Button.focus', {'sticky': 'nswe', 'children': [
                        ('Button.label', {'sticky': 'nswe'})]})]})]})])
        style.configure(name, background=BG, foreground=ink, arrowcolor=ink, relief='flat',
                        font=(STRONG, 10), borderwidth=0, anchor='center',
                        padding=(12, 6 if name.startswith('Compact') else 8))
        style.map(name, background=[('disabled', BG), ('!disabled', BG)],
                  foreground=[('disabled', DIM), ('pressed', TEXT)])
    style.map('Credential.Compact.TButton', background=[('disabled', CARD), ('!disabled', CARD)])
    style.configure('Nav.TMenubutton', padding=(4, 5), borderwidth=0, arrowcolor=MUTED, width=8)
    style.map('Nav.TMenubutton', background=[('!disabled', BG)], foreground=[('active', DOWN), ('!disabled', MUTED)])
    for name in ('TCombobox', 'TEntry', 'TSpinbox'):
        style.configure(name, fieldbackground=FIELD, foreground=TEXT, background=PANEL,
                        padding=(8, 6), arrowcolor=MUTED, arrowsize=14, insertcolor=TEXT,
                        lightcolor=FIELD, darkcolor=FIELD, bordercolor=EDGE, relief='flat')
        style.map(name, fieldbackground=[('disabled', CARD), ('readonly', FIELD)],
                  foreground=[('disabled', DIM), ('readonly', TEXT)],
                  background=[('active', HOVER), ('!active', PANEL)],
                  selectbackground=[('readonly', FIELD), ('!readonly', HOVER)],
                  selectforeground=[('disabled', DIM), ('readonly', TEXT)],
                  bordercolor=[('focus', UP), ('active', DIM)], arrowcolor=[('disabled', DIM)])
    style.configure('Treeview', background=CARD, foreground=TEXT, fieldbackground=CARD,
                    rowheight=34, borderwidth=0, lightcolor=CARD, darkcolor=CARD,
                    bordercolor=CARD, font=(FACE, 10))
    style.layout('Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
    style.configure('Treeview.Heading', background=PANEL, foreground=MUTED,
                    lightcolor=PANEL, darkcolor=PANEL, bordercolor=PANEL,
                    relief='flat', padding=(3, 6), font=(STRONG, 9))
    style.map('Treeview.Heading', background=[('active', HOVER)])
    style.map('Treeview', background=[('selected', HOVER)], foreground=[('selected', TEXT)])
    style.configure('Links.Treeview', rowheight=34)
    style.map('Links.Treeview', background=[('selected', '#132236')],
              foreground=[('selected', TEXT)])
    style.configure('Links.Treeview.Item', padding=(9, 8, 0, 0))
    style.layout('Links.Treeview.Item', [('Treeitem.padding', {
        'sticky': 'nswe', 'children': [('Treeitem.image', {'side': 'left', 'sticky': 'ns'})]})])
    for direction in ('Vertical', 'Horizontal'):
        s = direction+'.TScrollbar'
        style.configure(s, arrowsize=12, background=EDGE, arrowcolor=MUTED, bordercolor=FIELD,
                        lightcolor=EDGE, darkcolor=EDGE, troughcolor=FIELD, gripcount=0)
        style.map(s, background=[('active', HOVER), ('pressed', DIM)])
    root.check_icons = [check_image(root, state, disabled) for disabled in (False, True)
                        for state in (False, True)]
    off, on, dim, selected_dim = root.check_icons
    style.element_create('Link.indicator', 'image', off, ('disabled', 'selected', selected_dim),
                         ('disabled', dim), ('selected', on), sticky='w')
    style.layout('TCheckbutton', [('Checkbutton.padding', {'sticky': 'nswe', 'children': [
        ('Link.indicator', {'side': 'left'}),
        ('Checkbutton.focus', {'side': 'left', 'children': [('Checkbutton.label', {})]})]})])
    style.configure('TCheckbutton', padding=2, foreground=TEXT, background=CARD)
    style.map('TCheckbutton', background=[('active', CARD)],
              foreground=[('disabled', DIM), ('active', DOWN)])
    style.configure('Zoom.TCheckbutton', background=BG)
    style.configure('Protocol.TRadiobutton', padding=(12, 7), font=(STRONG, 10),
                    foreground=MUTED, background=FIELD, anchor='center')
    style.layout('Protocol.TRadiobutton', [('Radiobutton.padding', {'sticky': 'nswe', 'children': [
        ('Radiobutton.focus', {'sticky': 'nswe', 'children': [('Radiobutton.label', {'sticky': 'nswe'})]})]})])
    style.map('Protocol.TRadiobutton', background=[('selected', ACTIVE), ('active', HOVER)],
              foreground=[('disabled', DIM), ('selected', DOWN), ('active', TEXT)])
    return style
