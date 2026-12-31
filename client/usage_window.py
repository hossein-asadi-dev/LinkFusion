import sqlite3
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import client_theme as ui
import usage


def state(cap, total):
    if cap and total >= cap:
        return "Limit reached"
    if cap and total * 10 >= cap * 9:
        return "Near limit"
    return ""


class UsagePanel:
    def __init__(self, root, bar, adapters):
        self.root, self.adapters = root, adapters
        self.window = None
        self.session = ""
        self.states = {}
        self.button = ttk.Button(bar, text="Usage", style="Compact.TButton", command=self.open)
        self.button.pack(side="left", padx=8)
        self.path = usage.database()
        try:
            usage.initialize(self.path)
        except (OSError, sqlite3.Error) as exc:
            self.button.config(text="Usage error")
            messagebox.showerror("Usage", str(exc), parent=root)
        root.after(1000, self.poll)

    def poll(self):
        try:
            self.refresh()
        except (OSError, sqlite3.Error):
            self.button.config(text="Usage error")
        finally:
            self.root.after(1000, self.poll)

    def refresh(self):
        self.caps, today, session = usage.snapshot(self.path, self.session)
        names = sorted(set(self.adapters()) | set(self.caps) | set(today) | set(session))
        self.states = {n: state(self.caps.get(n), sum(today.get(n, ()))) for n in names}
        notice = ("Limit reached" if "Limit reached" in self.states.values()
                  else "90% used" if any(self.states.values()) else "")
        self.button.config(text="Usage" + (" ! " + notice if notice else ""))
        if not self.window or not self.window.winfo_exists():
            return
        def total(data):
            return sum(map(sum, data.values())) / 1e6
        self.summary.config(text=f"Session   {total(session):,.2f} MB       Today   {total(today):,.2f} MB")
        for old in self.table.get_children():
            if old not in names:
                self.table.delete(old)
        for n in names:
            d, u = today.get(n, (0, 0))
            sd, su = session.get(n, (0, 0))
            cap = self.caps.get(n, 0)
            values = [n, *(f"{v/1e6:,.2f}" for v in (sd, su, d, u, d+u)),
                      f"{cap//1000000:,}" if cap else "Unlimited", self.states[n]]
            if not self.table.exists(n):
                self.table.insert("", "end", iid=n)
            self.table.item(n, values=values, tags=("alert",) if self.states[n] else ())
        if names and not self.table.selection():
            self.table.selection_set(names[0])

    def open(self):
        if self.window and self.window.winfo_exists():
            self.window.lift()
            return
        w = self.window = tk.Toplevel(self.root, bg=ui.BG, padx=16, pady=14)
        w.title("LinkFusion | Data usage")
        def label(text, color=ui.MUTED):
            item = tk.Label(w, text=text, fg=color, bg=ui.BG, font=(ui.FACE, 10), justify="left")
            item.pack(anchor="w", pady=4)
            return item
        self.summary = label("", ui.DOWN)
        self.summary.config(font=(ui.STRONG, 14))
        label("Traffic in MB   /   Daily limits include upload and download and reset at local midnight.")
        columns = ["Adapter", "Session ↓", "Session ↑", "Today ↓", "Today ↑", "Today total", "Daily limit", "Status"]
        self.table = ttk.Treeview(w, columns=columns, show="headings", selectmode="browse", height=7)
        for col in columns:
            self.table.heading(col, text=col)
            self.table.column(col, width=160 if col=="Adapter" else 124 if col=="Status" else 102,
                              anchor="w" if col=="Adapter" else "center")
        self.table.tag_configure("alert", foreground="#ffbe58")
        scroll = ttk.Scrollbar(w, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(fill="both", expand=True, pady=6)
        scroll.place(in_=self.table, relx=1, rely=0, relheight=1, anchor="ne")
        bar = tk.Frame(w, bg=ui.BG)
        bar.pack(fill="x", pady=8)
        tk.Label(bar, text="Daily limit (MB)   ·   0 = unlimited", bg=ui.BG, fg=ui.TEXT).pack(side="left")
        self.limit = tk.StringVar()
        ttk.Entry(bar, width=12, textvariable=self.limit).pack(side="left", padx=10)
        ttk.Button(bar, text="Save limit", command=self.save, style="Primary.TButton").pack(side="left")
        ttk.Button(bar, text="Export CSV", command=self.export, style="Compact.TButton").pack(side="right")
        self.note = label("Usage warns at 90%. Select an adapter above to edit its limit.", ui.UP)
        label("UDP and MPTCP include IPv4/UDP headers. SSH counts tunnel frames only and stops the entire session at the limit.\n"
              "Direct traffic is excluded. In-flight packets may exceed the limit. Limits follow the adapter name across profiles.")
        self.table.bind("<<TreeviewSelect>>", self.select)
        self.refresh()

    def select(self, event):
        if self.table.selection():
            self.limit.set(str(self.caps.get(self.table.selection()[0], 0)//1000000))

    def save(self):
        if not self.table.selection():
            return
        name = self.table.selection()[0]
        try:
            usage.set_limit(self.path, name, int(self.limit.get()))
            self.refresh()
            self.note.config(text=f"Saved for {name}. Apply to restore an adapter skipped at startup.")
        except (ValueError, sqlite3.Error, OSError) as exc:
            messagebox.showerror("Daily limit", str(exc), parent=self.window)

    def export(self):
        filename = filedialog.asksaveasfilename(parent=self.window, initialfile="LinkFusion-usage.csv",
                                               defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if filename:
            try:
                usage.export(self.path, filename)
                self.note.config(text="Exported all sessions by minute.")
            except (OSError, sqlite3.Error) as exc:
                messagebox.showerror("Export", str(exc), parent=self.window)
