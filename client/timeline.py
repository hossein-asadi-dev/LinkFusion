"""Linked, sample-based charts for the current Relay stability run."""
from bisect import bisect_left, bisect_right
import math
import tkinter as tk
import client_theme as ui
from tkinter import ttk
from stability import MIN_SPEED_SAMPLE

BG, GRID, MUTED = ui.BG, ui.EDGE, ui.MUTED
TOTAL, LINKS = ui.TEXT, (ui.DOWN, ui.UP)
AMBER, RED = ui.GOLD, ui.RED
CHARTS = (('Upload', 'speed', 'Mbps'), ('KCP retries', 'retry', '%'),
          ('Mean ACK', 'ack', 'ms'), ('Upload share', 'share', '%'))


def stamp(seconds):
    tenths = round(seconds*10)
    return f'{tenths//600:02d}:{tenths%600/10:04.1f}'


def series(point, key):
    values = [link[key] for link in point['links']]
    return ([point['rate']] if key=='speed' else []) + values


class Timeline(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent, bg=BG, padx=14, pady=10)
        self.withdraw()
        self.transient(parent)
        self.protocol('WM_DELETE_WINDOW',self.withdraw)
        self.title('Relay · Stability timeline')
        self.minsize(810,550)
        bar = tk.Frame(self,bg=BG)
        bar.pack(fill='x')
        tk.Label(bar, text='Stability timeline', bg=BG, fg=TOTAL,
                 font=(ui.STRONG, 14)).pack(side='left', padx=(0, 20))
        for label, fn in [('Lowest speed',self.lowest),('Previous',lambda:self.step(-1)),
                          ('Next',lambda:self.step(1)),('Live / latest',self.latest)]:
            ttk.Button(bar, text=label, command=fn, style='Compact.TButton').pack(side='left',padx=(0,5))
        self.zoom = tk.BooleanVar()
        ttk.Checkbutton(bar, text='60 s window', style='Zoom.TCheckbutton', variable=self.zoom, command=self.draw).pack(side='right')
        self.canvas = c = tk.Canvas(self,width=960,height=432,bg=ui.CARD,highlightthickness=0)
        c.pack(fill='both',expand=True,pady=(8,0))
        self.status = tk.Label(self,bg=ui.CARD,padx=10,fg=TOTAL,anchor='w',justify='left',height=2,
                               wraplength=680,font=(ui.STRONG,11))
        self.status.pack(fill='x')
        self.reason = tk.Label(self,bg=ui.CARD,padx=10,fg=AMBER,anchor='w',justify='left',height=2,
                               wraplength=680,font=('Segoe UI',9))
        self.reason.pack(fill='x')
        self.decisions = ttk.Combobox(self,state='readonly')
        self.decisions.bind('<<ComboboxSelected>>',self.jump)
        self.reset([],False)
        tk.Label(self,bg=BG,fg=MUTED,anchor='w',font=('Segoe UI',9),
                 text='Move to inspect · Click to pin · ← / → to step     |     Gold = adaptive decision · Red = failure or rerouting').pack(fill='x')
        c.bind('<Configure>',lambda _:self.draw())
        c.bind('<Motion>',self.hover)
        c.bind('<Leave>',lambda _:self.inspect(self.index()))
        c.bind('<Button-1>',self.pin)
        self.bind('<Left>',lambda _:self.step(-1))
        self.bind('<Right>',lambda _:self.step(1))

    def reset(self, names, adaptive):
        self.withdraw()
        self.names, self.adaptive = names, adaptive
        self.points, self.times, self.routes = [], [], []
        self.pinned = None
        self.zoom.set(False)
        self.decisions.configure(values=())
        self.decisions.set('No adaptive decisions yet')
        self.decisions.pack_forget()

    def add(self, data):
        if 'point' in data:
            point = data['point']
            self.points.append(point)
            self.times.append(point['time'])
        if 'route' in data:
            self.routes.append(data['route'])
            self.decisions.configure(values=[self.describe(e)+'   '+e.get('reason','') for e in self.routes])
            if self.pinned is None:self.decisions.current(len(self.routes)-1)
        if self.winfo_viewable():self.draw()

    def show(self):
        if self.adaptive:self.decisions.pack(fill='x',pady=4)
        self.deiconify()
        self.lift()
        self.draw()

    def index(self):
        return len(self.points)-1 if self.pinned is None else self.pinned

    def latest(self):
        self.pinned = None
        if self.routes:self.decisions.current(len(self.routes)-1)
        self.draw()

    def describe(self,event):
        links = ' + '.join(self.names[n-1] for n in event['group'])
        return f"{stamp(event['time'])}    {event['action']} → {links}"

    def jump(self, event):
        if self.points and self.decisions.current()>=0:
            t = self.routes[self.decisions.current()]['time']
            self.pinned = min(len(self.points)-1,bisect_left(self.times,t))
            self.draw()

    def lowest(self):
        valid = [i for i,p in enumerate(self.points) if p['rate'] is not None and p['size']>=MIN_SPEED_SAMPLE]
        if valid:
            self.pinned = min(valid,key=lambda i:self.points[i]['rate'])
            self.draw()
        else:
            self.reason.config(text=f'No successful uploads of at least {MIN_SPEED_SAMPLE//1000} kB.')

    def step(self, delta):
        if self.points:
            self.pinned = max(0,min(self.index()+delta,len(self.points)-1))
            self.draw()

    def nearest(self, x):
        t = self.start + (x-self.left)/self.scale
        i = bisect_left(self.times,t)
        if i and (i==len(self.times) or t-self.times[i-1]<self.times[i]-t):
            i -= 1
        return min(self.hi-1,max(self.lo,i))

    def hover(self, event):
        if self.points and self.pinned is None:self.inspect(self.nearest(event.x))

    def pin(self, event):
        if self.points:
            self.pinned = self.nearest(event.x)
            self.draw()

    def x(self, t):
        return self.left+(t-self.start)*self.scale

    def draw(self):
        c = self.canvas
        c.delete('all')
        if not self.points:
            self.status.config(text='Waiting for the first upload…')
            return
        self.left, self.right = 116, max(550,c.winfo_width()-117)
        self.status.configure(wraplength=max(680,c.winfo_width()-26))
        self.reason.configure(wraplength=max(680,c.winfo_width()-26))
        self.height = (max(320,c.winfo_height())-58)/4
        end = max(1,self.times[-1],self.routes[-1]['time'] if self.routes else 0)
        self.start = 0
        if self.zoom.get() and end>60:
            self.start = max(0,min(end-60,self.times[self.index()]-30))
            end = self.start+60
        self.scale = (self.right-self.left)/(end-self.start)
        lo, hi = bisect_left(self.times,self.start), bisect_right(self.times,end)
        self.lo, self.hi = lo, hi
        visible = self.points[lo:hi]
        xs = [self.x(p['time']) for p in visible]
        for i,(name,color) in enumerate(zip(['Total at relay',*self.names],[TOTAL,*LINKS])):
            c.create_text(8+i*200,11,anchor='w',fill=color,text='━  '+name,font=('Segoe UI',10,'bold'))
        for j in range(6):
            t = self.start+j*(end-self.start)/5
            x = self.x(t)
            c.create_line(x,30,x,24+4*self.height,fill=GRID)
            c.create_text(x,40+4*self.height,text=stamp(t),fill=MUTED)
        self.plots = []
        for j,(label,key,unit) in enumerate(CHARTS):
            top, bottom = 34+j*self.height, 18+(j+1)*self.height
            values = [series(p,key) for p in visible]
            peak = max((v for row in values for v in row if v is not None),default=0)
            cap = 100 if key=='share' else max(1,math.ceil(peak))
            colors = ([TOTAL] if key=='speed' else []) + list(LINKS[:len(self.names)])
            self.plots.append((top,bottom,cap,colors))
            c.create_text(10,(top+bottom)/2,anchor='w',text=label+'\n'+unit,fill=MUTED)
            for y,value in ((top,cap),(bottom,0)):
                c.create_line(self.left,y,self.right,y,fill=GRID)
                c.create_text(self.left-6,y,anchor='e',text=str(value),fill=MUTED)
            for k,color in reversed(list(enumerate(colors))):
                line = []
                for x,row,point in zip(xs,values,visible):
                    small = key=='speed' and point['size']<MIN_SPEED_SAMPLE
                    if row[k] is None or small:
                        if len(line)>=4:c.create_line(*line,fill=color,width=2)
                        line = []
                        if small and row[k] is not None:
                            y = bottom-(bottom-top)*row[k]/cap
                            c.create_oval(x-3,y-3,x+3,y+3,outline=color)
                        continue
                    y = bottom-(bottom-top)*row[k]/cap
                    line.extend((x,y))
                    if len(xs)<150 or len(line)==2:
                        c.create_oval(x-2,y-2,x+2,y+2,fill=color,outline='')
                if len(line)>=4:c.create_line(*line,fill=color,width=2)
        for event in self.routes:
            if self.start<=event['time']<=end:
                x = self.x(event['time'])
                c.create_line(x,26,x,20+4*self.height,fill=AMBER,dash=(3,5))
        for x,p in zip(xs,visible):
            if p['rate'] is None or p['rerouted']:
                c.create_text(x,26,text='×' if p['rate'] is None else '◆',fill=RED)
        self.inspect(self.index())

    def inspect(self, i):
        if not self.points:return
        c = self.canvas
        c.delete('cursor')
        p = self.points[i]
        x = self.x(p['time'])
        c.create_line(x,29,x,22+4*self.height,fill=MUTED,dash=(2,3),tags='cursor')
        for (_,key,unit),(top,bottom,cap,colors) in zip(CHARTS,self.plots):
            for k,(v,color) in enumerate(zip(series(p,key),colors)):
                text = '—'
                if v is not None:
                    y = bottom-(bottom-top)*v/cap
                    c.create_oval(x-4,y-4,x+4,y+4,fill=color,outline=ui.CARD,tags='cursor')
                    text = f'{v:.2f} {unit}'
                c.create_text(self.right+10,top+7+k*17,text=text,anchor='w',fill=color,tags='cursor')
        route = 'Adaptive · all links' if self.adaptive else 'Fixed · all links'
        event = next((e for e in reversed(self.routes) if e['time']<=p['time']),None)
        if event:
            route = self.describe(event)
            if p['start']<event['time']:route += ' (during upload)'
        note = 'Failed' if p['rate'] is None else 'Rerouted' if p['rerouted'] else ''
        small = p['size']<MIN_SPEED_SAMPLE
        prev = None
        if not small:
            prev = next((self.points[j]['rate'] for j in range(i-1,-1,-1)
                         if self.points[j]['size']>=MIN_SPEED_SAMPLE),None)
        delta = f"{(p['rate']/prev-1)*100:+.1f}% vs previous" if prev and p['rate'] is not None and not small else ''
        parts = ['Pinned' if self.pinned is not None else '',f'#{i+1}',stamp(p['time']),
                 f"{p['size']/1000:.0f} kB",delta,route,note]
        self.status.config(text='   ·   '.join(filter(None,parts)))
        reason = event.get('reason','') if event and (not i or event['time']>self.times[i-1]) else ''
        if not reason:reason = p.get('note','')
        if small:reason = f'Under {MIN_SPEED_SAMPLE//1000} kB · excluded from speed statistics and drop detection'
        if 'weights' in p:
            weights = ' / '.join(f'{name} {w}%' for name,w in zip(self.names,p['weights']))
            reason += '   ·   Scheduling weights   '+weights
        self.reason.config(text=reason)
