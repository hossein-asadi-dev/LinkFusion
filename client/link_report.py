"""Non-modal comparison report. Keep partial results visible after disconnect."""
import tkinter as tk
import client_theme as ui
from tkinter import ttk, messagebox
from link_test import TESTS, UPLOAD_MB
import relay_upload
import stability
from timeline import Timeline

CLOUD = ('Compare speeds', 'Interrupt 4 seconds', 'Interrupt 14 seconds', 'Combined upload only')
DIRECT = ('Relay · 1 vs 4 streams', 'Relay · 1 stream', 'Relay · 4 streams')
MATRIX = 'Relay · Each + both'
STABILITY = 'Relay · Stability'
LOAD = 'Adaptive load'


class LinkReport(tk.Toplevel):
    def __init__(self, parent, begin, cancel, show_history, preferences=None):
        super().__init__(parent, bg=ui.BG, padx=20, pady=18)
        self.title('Link comparison')
        self.resizable(False, False)
        self.transient(parent)
        self.begin, self.cancel = begin, cancel
        self.preferences = preferences
        saved = preferences.get('tests') if preferences else {}
        self.running = False
        self.protocol('WM_DELETE_WINDOW', self.hide)
        self.columnconfigure(0, minsize=218)
        for i in (1, 2):
            self.columnconfigure(i, minsize=234)

        def label(row, col, text, span=1, color=ui.TEXT, size=10):
            table = 1 <= row <= 4
            fill = {1: ui.PANEL, 2: ui.CARD, 3: ui.CARD, 4: ui.ACTIVE}.get(row, ui.BG)
            widget = tk.Label(self, text=text, bg=fill, fg=color, padx=14 if table else 0,
                              pady=7 if table else 0, font=(ui.STRONG if row in (1, 4) else ui.FACE, size),
                              anchor='w', justify='left')
            widget.grid(row=row, column=col, columnspan=span, sticky='ew', pady=0 if table else 4)
            return widget

        tk.Label(self, text='Link test', bg=ui.BG, fg=ui.TEXT, font=(ui.STRONG, 16)).grid(
            row=0, column=0, sticky='w', pady=(0, 10))
        self.title_line = tk.Label(self, bg=ui.BG, fg=ui.MUTED, wraplength=460, justify='right')
        self.title_line.grid(row=0, column=1, columnspan=2, sticky='e', pady=(0, 10))
        self.headers = [label(1,col,header,color=ui.MUTED)
                        for col, header in enumerate(('Adapter','Download Mbps','Upload Mbps'))]
        self.cells = [[label(row,col,'—',color=ui.DOWN if row==4 else ui.TEXT,size=11)
                       for col in range(3)] for row in (2,3,4)]
        self.gain = label(5,0,'',3,ui.UP)
        label(6,0,'Test')
        self.duration = ttk.Combobox(self, state='readonly', width=23, values=CLOUD)
        self.duration.current(0)
        self.duration.grid(row=6,column=1,sticky='ew',padx=(0, 12),pady=(6, 3))
        self.target = ttk.Combobox(self,state='readonly',width=18)
        self.target.grid(row=6,column=2,sticky='ew',pady=(6, 3))
        self.sample_label = label(7,0,'Upload sample')
        self.size_box = ttk.Combobox(self, state='readonly', width=12,
                                     values=[f'{n} MB' for n in UPLOAD_MB])
        self.size_box.current(0)
        if saved.get('size') in self.size_box['values']:
            self.size_box.set(saved['size'])
        self.size_box.grid(row=7,column=1,sticky='ew',padx=(0, 12),pady=3)
        self.limits = tk.Frame(self,bg=self['bg'])
        self.limit_vars = {}
        for key, default, maximum in [('minutes',10,stability.MAX_MINUTES),('budget',20,stability.MAX_MB)]:
            value = saved.get(key)
            if type(value) is not int or not 1 <= value <= maximum:
                value = default
            self.limit_vars[key] = tk.StringVar(self, str(value))
        self.minutes = ttk.Spinbox(self.limits,from_=1,to=stability.MAX_MINUTES,width=6,textvariable=self.limit_vars['minutes'])
        self.budget = ttk.Spinbox(self.limits,from_=1,to=stability.MAX_MB,width=7,textvariable=self.limit_vars['budget'])
        for box, unit in ((self.minutes,'min'),(self.budget,'MB total')):
            box.pack(side='left')
            tk.Label(self.limits,text=unit,bg=self['bg'],fg=ui.TEXT).pack(side='left',padx=(4,16))
        self.phase = label(8,0,'',3,ui.GOLD)
        self.phase.config(wraplength=675)
        self.split = tk.Frame(self, height=6, width=1, bg=ui.UP)
        self.split_fill = tk.Frame(self.split, bg=ui.DOWN)
        self.split.grid(row=9, column=0, columnspan=3, sticky='ew')
        self.split.grid_remove()
        self.details = label(10,0,'',3,ui.MUTED,9)
        self.details.config(wraplength=675)
        self.probes = label(11,0,'',3)
        self.download = label(12,0,'',3)
        for field in (self.probes,self.download):
            field.config(wraplength=675)
        self.choice = label(13,0,'',3,ui.DOWN)
        self.choice.config(wraplength=675)
        self.cost = label(14,0,'',3,ui.MUTED,9)
        self.size_box.bind('<<ComboboxSelected>>',self.update_cost)
        self.duration.bind('<<ComboboxSelected>>',self.reset_table)
        self.target.bind('<<ComboboxSelected>>',self.show_path)
        self.action = ttk.Button(self,text='Start test',style='Primary.TButton',command=self.clicked)
        self.action.grid(row=15,column=2,sticky='e',pady=(12,0))
        self.timeline = Timeline(self)
        self.charts = ttk.Button(self,text='View timeline',command=self.timeline.show)
        self.history_button = ttk.Button(self,text='Test history',command=show_history)
        for box in (self.duration,self.target,self.size_box):
            box.bind('<<ComboboxSelected>>',self.remember,add='+')
        for var in self.limit_vars.values():
            var.trace_add('write',self.remember)

    def remember(self, *_):
        if not self.preferences or not hasattr(self,'session'):
            return
        saved = self.preferences.get('tests').copy()
        saved[self.test_group] = self.duration.get()
        saved['size'] = self.size_box.get()
        if self.is_stability() and len(self.names)==2:
            saved['load'] = self.target.get()
        elif self.duration.get() in CLOUD[1:3]:
            saved['interrupt'] = self.target.get()
        for key, maximum in [('minutes',stability.MAX_MINUTES),('budget',stability.MAX_MB)]:
            text = self.limit_vars[key].get().strip()
            if len(text)<=10 and text.isdecimal() and 1<=int(text)<=maximum:
                saved[key] = int(text)
        try:
            self.preferences.save('tests',saved)
        except OSError as error:
            self.phase.config(text=f'Cannot save test preferences: {error}')

    def is_direct(self):
        return self.duration.get() in DIRECT or self.is_matrix() or self.is_stability()

    def is_stability(self):
        return self.duration.get()==STABILITY

    def is_matrix(self):
        return self.duration.get()==MATRIX

    def streams(self):
        return relay_upload.MODES[DIRECT.index(self.duration.get())]

    def update_cost(self, event=None):
        mb = UPLOAD_MB[self.size_box.current()]
        if self.is_stability():
            self.target.config(state='disabled' if self.running or len(self.names)<2 else 'readonly')
            self.cost.config(text='All tunnel traffic counts. In-flight data may exceed the limit.')
            self.choice.config(text='Continuous uploads may use the full budget quickly. Enable Adaptive links first.'
                               if self.target.get()==LOAD else 'Periodic uploads on all links. Adaptive decisions paused.')
            return
        if self.is_matrix():
            self.target.config(state='disabled' if self.running else 'readonly')
            self.cost.config(text=f'Relay only  ·  6 × {mb} MB  ·  {6*mb} MB before overhead and retries')
            self.choice.config(text='Each adapter alone, then both. Choose a path at right for details.')
            return
        if self.is_direct():
            self.target.config(state='disabled')
            self.target.set('')
            rounds = len(self.streams())
            self.cost.config(text=f'Relay only  ·  {rounds} × {mb} MB  ·  {rounds*mb} MB before overhead and retries')
            self.choice.config(text='Uses all connected links. Each round sends the same total payload.')
            return
        interrupt = self.duration.current() in (1,2)
        only = self.duration.current()==3
        if self.target.current()<0:self.target.current(1)
        total = mb if only else 6*(1+mb) + (3 if interrupt else 0)
        count = '1 upload' if only else '6 downloads + 6 uploads'
        self.target.config(state='readonly' if interrupt and not self.running else 'disabled')
        self.cost.config(text=f'Cloudflare  ·  {count}  ·  About {total} MB before overhead and retries')
        if not self.rates:
            self.choice.config(text='One combined upload. Your current link choices will be restored.' if only
                               else 'The fastest measured links will be applied separately for each direction.')

    def hide(self):
        if self.running:self.cancel()
        self.timeline.withdraw()
        self.withdraw()

    def prepare(self, names, title, direct=False):
        if getattr(self,'session',None)!=(title,direct,tuple(names)):
            self.session = title,direct,tuple(names)
            options = (CLOUD if len(names)==2 else ()) + (DIRECT if direct else ())
            if direct and len(names)==2:options += (MATRIX,)
            if direct:options += (STABILITY,)
            self.duration.configure(values=options)
            self.test_group = ('relay' if direct else 'cloud') + str(len(names))
            saved = self.preferences.get('tests') if self.preferences else {}
            choice = saved.get(self.test_group)
            self.duration.set(choice if choice in options else DIRECT[0] if direct else CLOUD[0])
        self.title_line.config(text=title)
        self.names = names
        self.reset_table()

    def reset_table(self, event=None):
        direct = self.is_direct()
        load = self.target.get()==LOAD and self.is_stability() and len(self.names)==2
        self.timeline.reset(self.names,load)
        self.last_stats = None
        self.split.grid_remove()
        self.charts.grid_remove()
        self.history_button.grid_remove()
        titles = ('Link · ACKed Mbps','1 stream','4 streams') if direct else ('Adapter','Download Mbps','Upload Mbps')
        self.path_results = {}
        self.target.configure(values=tuple(self.names) + (('Combined',) if self.is_matrix() else ()))
        self.target.current(2 if self.is_matrix() else len(self.names)-1)
        saved = self.preferences.get('tests') if self.preferences else {}
        if self.duration.get() in CLOUD[1:3] and saved.get('interrupt') in self.names:
            self.target.set(saved['interrupt'])
        if self.is_matrix():titles = ('Path tested','1 stream Mbps','4 streams Mbps')
        if self.is_stability():
            if len(self.names)==2 and 'load' in saved:
                load = saved['load']==LOAD
            self.target.config(values=('Periodic',LOAD) if len(self.names)==2 else ('Periodic',))
            self.target.current(int(load))
            self.charts.grid(row=15,column=0,sticky='w',pady=(12,0))
            self.history_button.grid(row=15,column=1,sticky='w',pady=(12,0))
            self.charts.config(state='disabled')
            titles = ('Adapter','Mean ACK · Traffic','KCP retries / sends')
            self.sample_label.config(text='Duration / data limit')
            self.size_box.grid_remove()
            self.limits.grid(row=7,column=1,columnspan=2,sticky='w')
        else:
            self.sample_label.config(text='Upload sample')
            self.limits.grid_remove()
            self.size_box.grid()
        for i, (field, text) in enumerate(zip(self.headers, titles)):
            color = ui.MUTED if direct else (ui.MUTED, ui.DOWN, ui.UP)[i]
            field.config(text=text, fg=color)
            self.cells[2][i].config(fg=ui.DOWN if direct or i != 2 else ui.UP)
        names = list(self.names) + ['']*(2-len(self.names)) + ['Total at relay' if direct and not self.is_matrix() else 'Combined']
        if self.is_stability():names[-1]='All links'
        for cells, name in zip(self.cells, names):
            cells[0].config(text=name)
            for cell in cells[1:]:cell.config(text='—')
        self.rates = {}
        self.shared = set()
        self.interrupted = False
        self.phase.config(text='Choose a test. No network adapter will be disabled.')
        for field in (self.gain,self.probes,self.download,self.details):field.config(text='')
        self.update_cost()

    def clicked(self):
        if self.running:
            self.cancel()
            return
        self.remember()
        if self.is_stability():
            try:
                minutes, mb = self.minutes.get().strip(), self.budget.get().strip()
                if not minutes.isdecimal() or not mb.isdecimal():
                    raise ValueError
                code = stability.command(int(minutes),int(mb),self.target.get()==LOAD)
            except ValueError:
                self.phase.config(text=f'Enter whole numbers from 1 to {stability.MAX_MINUTES} min and 1 to {stability.MAX_MB} MB.')
                return
            self.begin(code)
            return
        if self.is_matrix():
            self.begin(relay_upload.MATRIX[UPLOAD_MB[self.size_box.current()]])
            return
        if self.is_direct():
            settings = self.streams(), UPLOAD_MB[self.size_box.current()]
            self.begin(next(key for key, value in relay_upload.COMMANDS.items() if value == settings))
            return
        mode = self.duration.current()
        duration = (0,4,14,0)[mode]
        if duration and not messagebox.askokcancel('Interrupt one link?',
            f'Block traffic on {self.target.get()} inside LinkFusion for {duration} seconds? '
            'Downloads may fail and Windows routing may stop. Pause important transfers first.',
            parent=self, default='cancel'):
            return
        settings = (self.target.current() if duration else 0, duration,
                    UPLOAD_MB[self.size_box.current()], mode==3)
        code = next(key for key, value in TESTS.items() if value == settings)
        self.begin(code)

    def state_running(self, active):
        self.running = active
        self.action.config(text='Cancel test' if active else 'Start test',
                           style='Danger.TButton' if active else 'Primary.TButton')
        for widget in (self.duration,self.target,self.size_box):
            widget.config(state='disabled' if active else 'readonly')
        for widget in (self.minutes,self.budget):
            widget.config(state='disabled' if active else 'normal')
        self.update_cost()

    def lane_details(self, rows, with_rate=False, path=None):
        diagnostics = []
        for i,(name, stats) in enumerate(zip(self.names, rows)):
            if path in (0,1) and path!=i:continue
            ack = '—' if stats['ack_ms'] is None else f"{stats['ack_ms']:.0f} ms"
            retries = stats['retries'] if stats['retries'] is not None else '—'
            if stats.get('retry_pct') is not None:
                retries = f"{retries} ({stats['retry_pct']:.2f}%)"
            rate = f"  {stats['mbps']:.2f} Mbps" if with_rate else ''
            switch = ''
            if stats.get('switches') or stats.get('switch_ms'):
                switch = f"  ·  Local failovers {stats['switches']}, {stats['switch_ms']} ms ({stats['reason']})"
            elif stats.get('recovered'):
                switch = '  ·  Rerouted traffic'
            diagnostics.append(f'{name}{rate}   ACK {ack}  ·  KCP retries {retries}{switch}')
        return ('\n' if with_rate else '    |    ').join(diagnostics)

    def show_path(self, event=None):
        if self.is_stability():
            self.update_cost()
            return
        if not self.is_matrix():return
        path = self.target.current()
        for count, field in ((1,self.probes),(4,self.download)):
            row = self.path_results.get((path,count))
            if not row:
                field.config(text='')
                continue
            info = row['issue']
            if 'lanes' in row:
                info = (info+'  ·  ' if info else '')+self.lane_details(row['lanes'],True,path)
                if row['reorder'] is not None:info += f"  ·  Peak wait {row['reorder']:.1f} ms"
            field.config(text=f'{count}×   {info}')
        notes = []
        if all((path,n) in self.rates for n in (1,4)):
            delta = 100*(self.rates[path,4]/self.rates[path,1]-1)
            notes.append(f'{self.target.get()}   4 vs 1    {delta:+.1f}%')
        if any(r['issue'] for r in self.path_results.values()):
            notes.append('Incomplete and * results excluded from gains.')
        self.details.config(text='   ·   '.join(notes) or 'Rates measured at relay. Select a path to inspect each round.')

    def path_result(self, data):
        path, count = data['path'],data['streams']
        self.path_results[path,count] = data
        value = data['issue']
        if 'rate' in data:
            value = f"{data['rate']:.2f}" + (' *' if data['issue'] else '')
            if not data['issue']:self.rates[path,count] = data['rate']
        self.cells[path][1 if count==1 else 2].config(text=value)
        gains = []
        for streams in (1,4):
            rows = [self.path_results.get((i,streams)) for i in range(3)]
            if all(row and not row['issue'] for row in rows):
                best = max(rows[0]['rate'],rows[1]['rate'])
                gains.append(f"{streams}×  {100*(rows[2]['rate']/best-1):+.1f}%")
        if gains:self.gain.config(text='Combined vs best single     '+'     '.join(gains))
        self.target.current(path)
        self.show_path()

    def direct_result(self, data):
        if 'path' in data:
            self.path_result(data)
            return
        count = data['streams']
        col = 1 if count==1 else 2
        self.rates[count] = rate = data['rate']
        self.cells[2][col].config(text=f'{rate:.2f} Mbps')
        for row, stats in enumerate(data['lanes']):
            self.cells[row][col].config(text=f"{stats['mbps']:.2f}")
        delay = data['reorder']
        gap = 'unavailable' if delay is None else f'{delay:.1f} ms'
        warning = ''
        if any(r['recovered'] for r in data['lanes']):
            warning = '  ·  Failover detected'
        elif any(not r['count'] for r in data['lanes']):
            warning = '  ·  Missing link acknowledgements'
        field = self.probes if count==1 else self.download
        field.config(text=f'{count}×   ' + self.lane_details(data['lanes'])+f'\nPeak relay reorder wait   {gap}'+warning)
        self.details.config(text='Per-link rates include tunnel frames. Total uses the acknowledged test payload.')
        if 1 in self.rates and 4 in self.rates:
            delta = 100*(self.rates[4]/self.rates[1]-1)
            self.gain.config(text=f'4 streams vs 1    {delta:+.1f}%')

    def stability_result(self, data):
        rows = data['lanes']
        total = {k:sum(r[k] for r in rows) for k in ('count','delay','pushes','retries','wire')}
        switches = []
        for name, row in zip(self.names,rows):
            switch = f"{name}  {row['switches']} ({row['switch_ms']/1000:.2f} s)"
            if row['recovered']:switch += ' · rerouted'
            switches.append(switch)
        for cells, row in zip(self.cells[:len(rows)]+[self.cells[2]],rows+[total]):
            ack = f"{1000*row['delay']/row['count']:.0f} ms" if row['count'] else '—'
            n, sent = row['retries'], row['pushes']
            value = f'{n:,} / {sent:,}  ({100*n/sent:.2f}%)' if sent else '—'
            cells[1].config(text=f"{ack} · {row['wire']/stability.MB:.2f} MB")
            cells[2].config(text=value)
        elapsed = data['elapsed']
        self.gain.config(text=f"{elapsed//60:02d}:{elapsed%60:02d} / {data['seconds']//60} min"
                         f"     ·     Tunnel   {data['wire']/stability.MB:.2f} / {data['limit']/stability.MB:.0f} MB")
        self.phase.config(text='Monitoring stability at relay')
        self.details.config(text=f"Uploads   {data['passed']} passed    ·    {data['failed']} failed"
                            f"    ·    Payload reserved   {data['reserved']/stability.MB:.2f} MB")
        summary = ''
        if data['speeds']:
            speeds = '   /   '.join(f'{v:.2f}' for v in data['speeds'])
            summary = f'Upload min / mean / max     {speeds} Mbps'
        if data.get('excluded'):
            summary += f"  ·  {data['excluded']} under {stability.MIN_SPEED_SAMPLE//1000} kB excluded from speeds"
        self.probes.config(text=summary.lstrip(' ·'))
        self.download.config(text='Local failovers     '+'    |    '.join(switches))

    def update_result(self, data):
        if 'point' in data or 'route' in data:
            self.timeline.add(data)
            if self.timeline.points:self.charts.config(state='normal')
        if 'stability' in data:
            self.last_stats = data['stability']
            self.stability_result(data['stability'])
        if 'direct' in data:
            self.direct_result(data['direct'])
        if 'last_upload' in data:
            self.probes.config(text='Last combined upload · ACKed rates\n'+self.lane_details(data['last_upload'], True))
        if 'phase' in data:
            prefix = ''
            if 'path' in data:
                self.target.current(data['path'])
                self.show_path()
                prefix = self.target.get()+'  ·  '
            self.phase.config(text=prefix+data['phase'])
        if 'share' in data:
            split = '  ·  '.join(f'{name} {share:.0f}%' for name,share in zip(self.names,data['share']))
            detail = f"Upload split   {split}    |    KCP retries {data['retries']}"
            if data['ack_ms'] is not None:detail += f"  ·  Mean ACK {data['ack_ms']:.0f} ms"
            self.details.config(text=detail)
            if len(data['share']) == 2 and sum(data['share']) > 0:
                self.split.grid()
                fraction = data['share'][0] / sum(data['share'])
                self.split_fill.place(x=0, y=0, relwidth=fraction, relheight=1)
        if 'rate' in data:
            i,j = data['row'],int(data['up'])
            rate = self.rates[i,j] = data['rate']
            value = f"{rate:.2f}  ({data['count']}/{data.get('attempts',2)})" if rate else 'Failed'
            self.cells[i][1+j].config(text=value)
            if i==2 and data['both'] and rate:self.shared.add(j)
            parts=[]
            for col, name in enumerate(('Down','Up')):
                a,b,c = (self.rates.get((r,col)) for r in range(3))
                if a and b and c:
                    delta = round(100*(c/max(a,b)-1))
                    parts.append(f'{name} {delta:+d}%' if col in self.shared else name+' on one link')
            if parts:self.gain.config(text='Combined vs best single     '+'     '.join(parts))
        if data.get('interrupted'):
            self.interrupted=True
            self.download.config(text='3 MB download in progress')
        if 'total' in data:
            sec=data['recovery']
            recovery='Waiting for response' if sec is None else f'First response after return  {sec:.2f} s'
            self.probes.config(text=f"During interruption  {data['passed']}/{data['total']} probes passed     ·     {recovery}")
        if 'bulk' in data:
            result = '3 MB download completed' if data['bulk'] else '3 MB download failed'
            amount = data.get('rerouted')
            detail = 'Failover unavailable' if amount is None else f'Failover traffic received  {amount/1024:,.1f} KiB'
            self.download.config(text=f'{result}     ·     {detail}')
        if 'done' in data:
            self.state_running(False)
            result = data['done']
            if result == 'Complete':
                result += f'  ·  {self.size_box.get()} per round'
            self.phase.config(text=result)
            if self.interrupted and 'progress' in self.download['text']:
                self.download.config(text='Download completion unconfirmed')
