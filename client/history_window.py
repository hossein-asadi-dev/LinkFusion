"""Browse and compare saved Adaptive load measurements without an active tunnel."""
import sqlite3
from datetime import datetime
from pathlib import Path
import tkinter as tk
import client_theme as ui
from tkinter import filedialog, messagebox, ttk

import adaptive_history as history
from history_export import export_json
from timeline import Timeline, BG, GRID, MUTED, AMBER


class HistoryWindow(tk.Toplevel):
    def __init__(self,parent):
        super().__init__(parent,bg=BG,padx=16,pady=12)
        self.title('LinkFusion · Adaptive load history')
        self.transient(parent)
        self.minsize(720,460)
        self.geometry(f'{min(1140,self.winfo_screenwidth()-70)}x{min(740,self.winfo_screenheight()-100)}')
        self.columnconfigure(0,weight=1)
        self.rowconfigure(2,weight=1)
        self.rowconfigure(4,weight=3)
        self.entries = {}
        bar = tk.Frame(self,bg=BG)
        bar.grid(row=0,column=0,sticky='ew')
        tk.Label(bar,bg=BG,fg=ui.TEXT,font=(ui.STRONG,16),
                 text='Test history').pack(side='left')
        self.delete = ttk.Button(bar,text='Delete selected',style='Danger.TButton',command=self.remove)
        self.delete.pack(side='right')
        self.export_button = ttk.Button(bar,text='Export JSON…',style='Primary.TButton',command=self.export_selected)
        self.export_button.pack(side='right',padx=(0,8))
        self.open = ttk.Button(bar,text='View timeline',command=self.view)
        self.open.pack(side='right',padx=8)
        ttk.Button(bar,text='Recent two',command=self.reload).pack(side='right')
        self.hint = tk.Label(self,bg=BG,fg=MUTED,anchor='w')
        self.hint.grid(row=1,column=0,sticky='ew',pady=(6,14))
        self.listing = self.table(2,'extended')
        fields = [('Run',58),('Started',155),('Session',165),('Adapters',180),
                  ('Elapsed',76),('MB',70),('Mean Mbps',92),('Retries',76),('Status',145)]
        self.listing.configure(columns=[label for label,_ in fields],show='headings')
        for label,width in fields:
            self.listing.heading(label,text=label)
            self.listing.column(label,width=width,minwidth=width,anchor='center')
        self.listing.tag_configure('partial',foreground=AMBER)
        self.listing.bind('<<TreeviewSelect>>',self.compare)
        self.listing.bind('<Double-1>',self.double_click)
        self.note = tk.Label(self,bg=BG,anchor='w',fg=MUTED,justify='left')
        self.note.grid(row=3,column=0,sticky='ew',pady=12)
        self.details = self.table(4,'none')
        self.details.configure(show='headings')
        self.details.tag_configure('key',foreground=ui.DOWN,background=GRID)
        self.reload()

    def table(self,row,selectmode):
        frame = tk.Frame(self,bg=BG)
        frame.grid(row=row,column=0,sticky='nsew')
        frame.rowconfigure(0,weight=1)
        frame.columnconfigure(0,weight=1)
        tree = ttk.Treeview(frame,selectmode=selectmode,height=4)
        v = ttk.Scrollbar(frame,orient='vertical',command=tree.yview)
        h = ttk.Scrollbar(frame,orient='horizontal',command=tree.xview)
        tree.configure(yscrollcommand=ui.scroll_set(v),xscrollcommand=ui.scroll_set(h))
        tree.grid(row=0,column=0,sticky='nsew')
        v.grid(row=0,column=1,sticky='ns')
        h.grid(row=1,column=0,sticky='ew')
        return tree

    def reload(self):
        self.listing.delete(*self.listing.get_children())
        self.entries = {}
        try:
            entries = history.runs()
            recent = []
            for key,run in entries.items():
                m = history.metrics(run)
                self.listing.insert('','end',iid=str(key),values=(
                    f'#{key}',run['started'][:19],run['session'],' + '.join(run['names']),
                    m['Elapsed'],m['Tunnel MB'],m['Mean Mbps'],m['KCP retries'],m['Status']),
                    tags=() if run['complete'] else ('partial',))
                if run['complete'] and len(recent)<2:recent.append(str(key))
            self.entries = entries
            self.hint.config(fg=MUTED,text=(
                'Ctrl or Shift + click to compare runs below. Double-click a run to reopen its timeline.'
                if entries else 'No saved tests yet. Run Link Test → Relay · Stability → Adaptive load.'))
            if entries:
                self.listing.selection_set(recent or [str(next(iter(entries)))])
                self.listing.yview_moveto(0)
        except (sqlite3.Error,OSError,ValueError,TypeError,KeyError):
            self.listing.delete(*self.listing.get_children())
            self.hint.config(fg=AMBER,text='Could not read local history. Check the LinkFusion data folder.')
        self.compare()

    def selected(self):
        return sorted(int(key) for key in self.listing.selection())

    def compare(self,event=None):
        ids = self.selected()
        self.open.config(state='normal' if len(ids)==1 else 'disabled')
        self.export_button.config(state='normal' if ids else 'disabled')
        self.delete.config(state='normal' if ids else 'disabled')
        selected = [self.entries[k] for k in ids]
        baseline, rows = history.comparison(selected)
        table = self.details
        table.delete(*table.get_children())
        table.configure(columns=['metric']+[f'run{k}' for k in ids])
        table.heading('metric',text='Measurement')
        table.column('metric',width=230,minwidth=200,stretch=False)
        for i,k in enumerate(ids):
            col = f'run{k}'
            table.heading(col,text=f'Run #{k}'+(' · baseline' if i==baseline and len(ids)>1 else ''))
            table.column(col,anchor='center',width=200,minwidth=185)
        for label,values in rows:
            highlight = label in ('Mean Mbps','KCP retries') or label.endswith(' · retries')
            table.insert('','end',values=[label,*values],tags=('key',) if highlight else ())
        table.xview_moveto(0)
        table.yview_moveto(0)
        note = 'Select two or more runs to compare.'
        if len(ids)>1:
            note = f'{len(ids)} runs · Partial runs are excluded from changes.'
            if baseline is not None:
                note += f'   Changes vs #{ids[baseline]} · pp = percentage points'
        settings = {(r['session'],tuple(sorted(r['names'])),r['stats'].get('limit'),
                     r['stats'].get('seconds')) for r in selected}
        if len(settings)>1:note += '\nSession, adapters or limits differ. Compare with care.'
        self.note.config(text=note,fg=AMBER if len(settings)>1 else MUTED)

    def double_click(self,event):
        item = self.listing.identify_row(event.y)
        if item:
            self.listing.selection_set(item)
            self.view()

    def view(self):
        keys = self.selected()
        if len(keys)!=1:return
        key = keys[0]
        run = self.entries[key]
        try:
            points,routes = history.timeline(key)
            if not points:raise ValueError
            chart = Timeline(self)
            chart.title(f"Adaptive load #{key} · {run['started'][:19]} · {run['session']}")
            chart.protocol('WM_DELETE_WINDOW',chart.destroy)
            chart.reset(run['names'],True)
            chart.points = points
            chart.times = [p['time'] for p in points]
            chart.routes = routes
            chart.decisions.configure(values=[chart.describe(e)+'   '+e.get('reason','') for e in routes])
            if routes:chart.decisions.current(len(routes)-1)
            else:chart.decisions.set('No adaptive decisions in this run')
            chart.show()
            return chart
        except (sqlite3.Error,OSError,ValueError,TypeError,KeyError,IndexError):
            self.hint.config(fg=AMBER,text='Timeline unavailable for this run.')

    def export_selected(self):
        keys = self.selected()
        if not keys:return
        path = filedialog.asksaveasfilename(parent=self, title=f'Export {len(keys)} selected Adaptive load tests',
            initialfile=datetime.now().strftime('LinkFusion-Adaptive-%Y%m%d-%H%M%S.json'),
            defaultextension='.json',filetypes=[('JSON','*.json')])
        if not path:return
        try:
            export_json(keys,path)
        except (sqlite3.Error,OSError,ValueError,TypeError,KeyError,IndexError) as error:
            messagebox.showerror('Cannot export tests',str(error),parent=self)
            return
        self.hint.config(fg=ui.DOWN,text=f'Exported {len(keys)} selected tests with timelines and decisions to {Path(path).name}')

    def remove(self):
        keys = self.selected()
        if not keys or not messagebox.askyesno('Delete saved tests?',
                f'Permanently remove {len(keys)} selected local results and their timelines?',
                parent=self,default='no'):return
        try:
            history.remove(keys)
            self.reload()
        except (OSError,sqlite3.Error):
            self.hint.config(fg=AMBER,text='Could not delete the selected local results.')
