import os,uuid
from usage_window import UsagePanel
import network_tasks as net
import client_theme as ui
from dashboard import Workspace,metrics,TrafficGraph,link_table
from hotspot import Sharing
import sqlite3
from datetime import datetime
import adaptive_history
from history_window import HistoryWindow
from selection import probe_mb
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
import relay_profiles as profiles
from preferences import Preferences
from profile_editor import ProfileEditor, TextImport, installed, passphrase, activation_file
from link_report import LinkReport
import subprocess as sp,sys,pathlib,threading,queue,json,collections
import ctypes,tempfile
if '--wsl' in sys.argv:os.environ['LINKFUSION_VM']='wsl'
assets=pathlib.Path(__file__).resolve().parent
ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('LinkFusion.Desktop')
root=tk.Tk()
root.iconbitmap(default=str(assets/'LinkFusion.ico'))
brand=tk.PhotoImage(file=str(assets/'LinkFusion.png'))
root.title('LinkFusion | Live')
bg,card,muted,white,mint,sky=ui.BG,ui.CARD,ui.MUTED,ui.TEXT,ui.DOWN,ui.UP
style=ui.install(root)
def label(parent,text,color=white,size=10,bold=False):
 return tk.Label(parent,text=text,fg=color,bg=parent['bg'],font=(ui.STRONG if bold else ui.FACE,size),anchor='w')
head=tk.Frame(root,bg=bg,padx=20);head.pack(fill='x')
tk.Label(head,image=brand,bg=bg).pack(side='left',padx=(0,8),pady=8)
label(head,'LinkFusion',white,16,True).pack(side='left',padx=(0,24))
ui.navigation(head,'\ue9d2','Overview',selected=True)
ui.navigation(head,'\uec4a','Tests',lambda:show_comparison())
ui.navigation(head,'\ue81c','History',lambda:show_history())
sharing_slot=tk.Frame(head,bg=bg);sharing_slot.pack(side='left',fill='y')
manage=ui.navigation(head,'\ue9e9','Profiles',menu=True)
badge=label(head,'●   Offline',muted,10,True)
badge.configure(bg=ui.PANEL,padx=12,pady=5)
badge.pack(side='right')
tk.Frame(root,bg=ui.EDGE,height=1).pack(fill='x')
workspace=Workspace(root)
panel=workspace.panel
bar=tk.Frame(panel,bg=bg);bar.pack(fill='x',pady=(2,10))
values,combined_fields,ping_note=metrics(panel)
def show_combined(data):
 for field,rate in zip(combined_fields,data.get('combined',(None,None))):
  field.config(text='Last combined test   '+('—' if rate is None else f'{rate:.2f} Mbps'))
history=collections.deque(maxlen=60)
graph=TrafficGraph(panel,history)
graph.pack(fill='x')
draw=graph.draw
linksbar=tk.Frame(panel,bg=bg);linksbar.pack(fill='x',pady=9)
label(linksbar,'Network links',white,13,True).pack(side='left')
info=label(linksbar,'Scanning…',muted,9);info.pack(side='left',padx=12)
checks=root.check_icons[:2]
tree=workspace.tree=link_table(panel)
prefs=Preferences()
restoring=False
def save_choices(*_):
 if restoring or not relay.get() or not supported:return
 try:
  prefs.save('relay:'+relay.get().lower(),{key:var.get() for key,var in controls.items()})
 except OSError as error:status.config(text=f'Cannot save preferences: {error}')
def remember_links(*_):
 try:
  prefs.remember_links([tree.set(ip,'link') for ip in tree.get_children()],
                       {tree.set(ip,'link') for ip in tree.selection()})
 except OSError as error:status.config(text=f'Cannot save adapters: {error}')
testpanel=tk.Frame(panel,bg=card,padx=12,pady=5)
testpanel.pack(fill='x',pady=(1,10))
def sync_links(*_):
 picked=set(tree.selection())
 running=set(active) if ready else set()
 for ip in tree.get_children():
  tree.item(ip,image=checks[ip in picked])
  state='Active' if ip in running else '—'
  if ready and ip in picked and ip not in running:state='Will add'
  if ip in running and ip not in picked:state='Will drop'
  if 'usage_panel' in globals() and usage_panel.states.get(tree.set(ip,'link'))=='Limit reached':state='Capped'
  tree.set(ip,'state',state)
 note=f'{len(picked)} of {len(tree.get_children())} selected'
 if not picked:note+='  ·  Select a link to connect'
 elif ready and picked!=running:note+='  ·  Click Apply to switch links'
 tree.redraw()
 info.config(text=note,fg=sky if ready and picked!=running else muted)
 update_cost()
 connect_btn.config(state='normal' if picked and mode.get() in supported else 'disabled')
def toggle(e):
 item=tree.focus() if e.keysym=='space' else tree.identify_row(e.y)
 if item:
  tree.focus_set();tree.focus(item);tree.selection_toggle(item);sync_links()
  return 'break'
tree.bind('<Button-1>',toggle)
tree.bind('<space>',toggle)
tree.bind('<<TreeviewSelect>>',sync_links,add='+')
tree.bind('<<TreeviewSelect>>',remember_links,add='+')
auto_select=tk.BooleanVar(value=True)
adaptive=tk.BooleanVar(value=True)
relay_session=tk.BooleanVar(value=False)
def settings_row(title):
 line=tk.Frame(panel,bg=card,padx=12,pady=5)
 line.pack(fill='x',pady=(1,0))
 title_label=label(line,title,muted,10,True)
 title_label.config(width=12)
 title_label.pack(side='left')
 return line
selection_bar=settings_row('Selection')
mode=tk.StringVar(value='UDP');whole=tk.BooleanVar(value=False);protect=tk.BooleanVar(value=False)
def option(parent,text,var,kind=None):
 if kind:return ttk.Radiobutton(parent,text=text,value=kind,variable=var,style='Protocol.TRadiobutton',cursor='hand2')
 return ttk.Checkbutton(parent,text=text,variable=var,cursor='hand2')
auto_box=option(selection_bar,'Auto-select on connect',auto_select)
auto_box.pack(side='left')
adaptive_box=option(selection_bar,'Adaptive links',adaptive)
adaptive_box.pack(side='left',padx=6)
relay_box=option(selection_bar,'Relay test session',relay_session)
cost_label=label(selection_bar,'',muted,9)
cost_label.config(anchor='e',justify='right',wraplength=310)
cost_label.pack(side='right')
def update_cost(*_):
 count=len(tree.selection())
 target=backend
 eligible=mode.get()=='UDP' or (mode.get()=='MPTCP' and not protect.get())
 can_test=mode.get()=='UDP' and 'UDP' in supported and launcher!='classic' and 1<=count<=2
 if can_test:
  if not relay_box.winfo_manager():relay_box.pack(side='left',before=cost_label)
 else:relay_box.pack_forget()
 direct=can_test and relay_session.get()
 auto_box.config(state='normal' if eligible and not direct else 'disabled')
 adaptive_box.config(state='normal' if eligible else 'disabled')
 if not relay.get():text='Profiles → Import text or New config'
 elif not supported:text='Edit config to add client keys'
 elif direct:
  text='Connect / Apply, then Link Test · Auto-select skipped'
 elif eligible and count>1 and auto_select.get():
  text=f'{target} · {probe_mb(count)} MB per connection before retries'
 elif eligible and adaptive.get():text='Adaptive uses live traffic only'
 else:text='Paused = excluded for this direction'
 cost_label.config(text=text)
auto_select.trace_add('write',update_cost)
relay_session.trace_add('write',update_cost)
protect.trace_add('write',update_cost)
try:initial=profiles.selected(sys.argv[1:],lambda:passphrase(root),lambda:activation_file(root))
except (OSError,ValueError) as error:
 if not isinstance(error,InterruptedError):messagebox.showerror('Cannot load config',str(error),parent=root)
 initial=''
relay=tk.StringVar(value=initial)
if not initial and '--connect' in sys.argv:sys.argv.remove('--connect')
def remember_profile(*_):
 try:profiles.remember(relay.get())
 except OSError as error:messagebox.showerror('Cannot save selection',str(error),parent=root)
def import_profile():
 path=filedialog.askopenfilename(parent=root,title='Import config',filetypes=[('LinkFusion config','*.json')])
 if not path:return
 try:
  select_profile(profiles.import_file(path,lambda:passphrase(root),lambda:activation_file(root)),'Config imported.')
 except InterruptedError:return
 except (OSError,ValueError) as error:messagebox.showerror('Cannot import config',str(error),parent=root)
def select_profile(name,note):
 picker.configure(values=profiles.names())
 relay.set(name.title())
 remember_profile()
 if supported:status.config(text=note+' Press Connect / Apply to use it.')
def open_editor(editing=False,folder=False):
 try:
  data=None
  if folder:
   path=filedialog.askdirectory(parent=root,title='Select the installed relay folder',initialdir=profiles.root())
   if not path:return
   data=installed(path)
  return ProfileEditor(root,relay.get(),editing,select_profile,data)
 except (ValueError,OSError) as error:messagebox.showerror('Cannot open config',str(error),parent=root)
def delete_profile():
 name=relay.get()
 if not messagebox.askyesno('Delete config',f'Delete "{name}" and its stored credentials? Original files and the active session will be kept.',parent=root,default='no'):return
 try:
  profiles.delete(name)
  select_profile('','Config deleted.')
 except (OSError,ValueError) as error:messagebox.showerror('Cannot delete config',str(error),parent=root)
def confirm_plain(action):
 if activated:return True
 return messagebox.askyesno('Private connection keys',
  f'{action} without a password? Anyone with this config can use your connection. '
  'Keep it private and avoid shared files or synced clipboards.',parent=root,default='no')
def copy_profile():
 if not confirm_plain('Copy config text'):return
 try:
  value=profiles.export_text(relay.get())
  root.clipboard_clear()
  root.clipboard_append(value)
  status.config(text='Config copied. The separate activation file is required.' if activated else 'Private config copied. Use Profiles → Import text on the other device.')
 except (OSError,ValueError,tk.TclError) as error:messagebox.showerror('Cannot copy config',str(error),parent=root)
def export_profile(kind='plain'):
 name=relay.get()
 title,suffix={'plain':('Export config without password','.plain.linkfusion.json'),
               'encrypted':('Export encrypted config','.linkfusion.json'),
               'template':('Export template without keys','.template.json')}[kind]
 if kind=='plain' and not confirm_plain('Save config'):return
 if activated and kind=='plain':title,suffix='Export activation config','.linkfusion.json'
 path=filedialog.asksaveasfilename(parent=root,title=title,
  initialfile=name.lower()+suffix,defaultextension='.json',filetypes=[('LinkFusion config','*.json')])
 if not path:return
 try:
  password=passphrase(root,True) if kind=='encrypted' else None
  profiles.export_file(name,path,password,plain=kind=='plain')
  status.config(text={'plain':'Config saved. The separate activation file is required.' if activated else 'Config saved without a password. Keep the file private.',
                      'encrypted':'Encrypted config exported. Keep the passphrase separate.',
                      'template':'Template exported without credentials.'}[kind])
 except InterruptedError:return
 except (OSError,ValueError) as error:messagebox.showerror('Cannot export config',str(error),parent=root)
label(bar,'Profile',muted).pack(side='left',padx=(0,10))
picker=ttk.Combobox(bar,textvariable=relay,values=profiles.names(),state='readonly',width=18)
picker.pack(side='left')
picker.bind('<<ComboboxSelected>>',remember_profile)
quick_import=ttk.Button(bar,text='Import config…',style='Primary.TButton',command=import_profile)
protocol_title=label(bar,'Protocol',muted)
protocol_title.pack(side='left',padx=(24,10))
protocols=tk.Frame(bar,bg=ui.FIELD,padx=3,pady=3)
protocols.pack(side='left')
radios={k:option(protocols,k,mode,k) for k in ('UDP','MPTCP','SSH')}
for radio in radios.values():radio.pack(side='left',padx=1)
profile_menu=tk.Menu(manage,tearoff=False)
manage.configure(menu=profile_menu)
profile_menu.add_command(label='New config…',command=open_editor)
profile_menu.add_command(label='Edit config…',command=lambda:open_editor(True))
profile_menu.add_command(label='Delete config…',command=delete_profile)
profile_menu.add_separator()
profile_menu.add_command(label='Import config…',command=import_profile)
profile_menu.add_command(label='Import text…',command=lambda:TextImport(root,select_profile))
profile_menu.add_command(label='Load installed folder…',command=lambda:open_editor(folder=True))
profile_menu.add_separator()
profile_menu.add_command(label='Copy config text',command=copy_profile)
profile_menu.add_command(label='Export config without password…',command=export_profile)
profile_menu.add_command(label='Export encrypted config…',command=lambda:export_profile('encrypted'))
profile_menu.add_command(label='Export template without keys…',command=lambda:export_profile('template'))
full_tunnel=tk.BooleanVar(value=False)
kill_switch=tk.BooleanVar(value=False)
controls=dict(mode=mode,auto_select=auto_select,adaptive=adaptive,relay_session=relay_session,
              whole=whole,full_tunnel=full_tunnel,kill_switch=kill_switch,protect=protect)
route_bar=settings_row('Routing')
routing=option(route_bar,'Route Windows traffic',whole)
routing.pack(side='left',padx=(0,10))
full_box=option(route_bar,'Full Tunnel',full_tunnel)
full_box.pack(side='left')
kill_box=option(route_bar,'Kill Switch',kill_switch)
kill_box.pack(side='left',padx=8)
route_note=label(route_bar,'',muted,9)
route_note.config(anchor='e',justify='right',wraplength=415)
route_note.pack(side='right')
def relay_changed(*_):
 global backend,launcher,supported,speed_note,activated,restoring
 try:data=profiles.load(relay.get()) if relay.get() else {}
 except (ValueError,OSError):data={}
 activated='_envelope' in data
 supported=profiles.modes(data)
 launcher=data.get('launcher')
 backend='Relay' if '--relay-test' in sys.argv else data.get('speed_test','Cloudflare')
 speed_note=f'{backend} · Speed Test up to 12 MB plus link samples'
 if not proc:testnote.config(text=speed_note)
 for action in ('Edit config…','Delete config…','Export template without keys…'):
  profile_menu.entryconfigure(action,state='normal' if data else 'disabled')
 for action in ('Copy config text','Export config without password…','Export encrypted config…'):
  profile_menu.entryconfigure(action,state='normal' if supported else 'disabled')
 for transport,widget in radios.items():
  widget.config(state='normal' if transport in supported else 'disabled')
 if activated:
  for action in ('Edit config…','Export encrypted config…'):profile_menu.entryconfigure(action,state='disabled')
 saved=prefs.get('relay:'+relay.get().lower())
 restoring=True
 try:
  preferred=saved.get('mode','UDP')
  if '--wsl' in sys.argv and backend!='Relay':preferred='MPTCP'
  mode.set(preferred if preferred in supported else supported[0] if supported else '')
  for key,var in controls.items():
   if key=='mode':continue
   default=key in ('auto_select','adaptive')
   value=saved.get(key,default)
   var.set(value if type(value) is bool else default)
 finally:restoring=False
 if relay.get():quick_import.pack_forget()
 else:quick_import.pack(side='left',before=protocol_title,padx=(8,0))
 if not data:status.config(text='Choose a config or open Profiles to import or create one.')
 elif not supported:status.config(text='Template only. Open Profiles → Edit config to add credentials.')
 elif not proc:status.config(text='Select your links')
 refresh_modes()
 sync_links()
confirmed_mode=None
choices={}
mode_area=tk.Frame(panel,bg=bg)
mode_area.pack(fill='x',pady=(5,0))
for i in (0,1):mode_area.columnconfigure(i,weight=1,uniform='profiles')
def refresh_modes(*_):
 update_cost()
 enabled=mode.get()=='MPTCP'
 graph.configure(height=84 if enabled else 134)
 if mode.get() not in ('UDP','MPTCP') and whole.get():whole.set(False)
 routing.config(state='normal' if mode.get() in ('UDP','MPTCP') else 'disabled')
 if not whole.get() and full_tunnel.get():full_tunnel.set(False)
 if not full_tunnel.get() and kill_switch.get():kill_switch.set(False)
 full_box.config(state='normal' if whole.get() else 'disabled')
 kill_box.config(state='normal' if full_tunnel.get() else 'disabled')
 note='Enable Route Windows traffic for system routing.'
 if whole.get():
  note='IPv4 TCP ports 80 and 443 via relay. Other traffic and DNS stay direct.' if mode.get()=='UDP' else 'IPv4 TCP via relay. UDP, IPv6 and DNS stay direct.'
 if full_tunnel.get():note='TCP + UDP + DNS · IPv4 + IPv6 · Internet via relay, LAN stays local.'
 if kill_switch.get():note='Blocks direct Internet on failure. Disconnect or run LinkFusion-Recover.cmd to restore.'
 route_note.config(text=note,fg=ui.GOLD if kill_switch.get() else muted)
 running=proc is not None and proc.stdin is not None
 for key,(frame,title,tag,desc,detail) in choices.items():
  chosen=enabled and protect.get()==key
  color=ui.GOLD if key else mint
  fill=('#30291f' if key else '#10342f') if chosen else card
  state='SELECTED' if not running else ('ACTIVE' if confirmed_mode==key else 'PENDING')
  frame.configure(bg=fill,highlightbackground=color if chosen else '#30415a')
  for widget in (title,tag,desc,detail):
   widget.configure(bg=fill,cursor='hand2' if enabled else 'arrow')
  title.configure(fg=color if chosen else white if enabled else muted)
  tag.configure(text=('✓  ' if state!='PENDING' else '')+state if chosen else '',fg=color)
  detail.configure(fg=color if chosen else muted)
 if not enabled:mode_area.pack_forget()
 elif not mode_area.winfo_manager():mode_area.pack(fill='x',pady=(5,0),before=footer)
def choose(key):
 if mode.get()!='MPTCP' or protect.get()==key:return
 if test_run:end_test('Canceled on mode change',cancel=True)
 protect.set(key)
 if proc and proc.stdin and getattr(proc,'transport','MPTCP')=='MPTCP' and proc.poll() is None:
  try:
   proc.stdin.write(b'R' if key else b'B');proc.stdin.flush()
   sync_adaptive()
   status.config(text='Switching mode…')
  except OSError:status.config(text='Disconnected')
 else:status.config(text='Press Connect / Apply to start with this mode.')
 refresh_modes()
for key,title,desc,detail in [(False,'Speed','Combine links for faster downloads','No speed cap  ·  Standard data use'),(True,'Stability','Send a copy over every link','4 Mbps cap  ·  ~2× data on two links')]:
 frame=tk.Frame(mode_area,bg=card,padx=12,pady=4,highlightthickness=1,highlightcolor=sky,takefocus=1,cursor='hand2')
 frame.grid(row=0,column=int(key),sticky='nsew',padx=(5,0) if key else (0,5))
 frame.columnconfigure(0,weight=1)
 heading=label(frame,title,white,13,True);heading.grid(row=0,column=0,sticky='w')
 tag=label(frame,'',mint,9,True);tag.grid(row=0,column=1,sticky='e')
 sub=label(frame,desc,white,10);sub.grid(row=1,column=0,columnspan=2,sticky='w')
 foot=label(frame,detail,muted,9);foot.grid(row=2,column=0,columnspan=2,sticky='w',pady=(2,0))
 choices[key]=(frame,heading,tag,sub,foot)
 for widget in choices[key]:widget.bind('<Button-1>',lambda e,k=key:choose(k))
 for event in ('<space>','<Return>'):frame.bind(event,lambda e,k=key:choose(k))
footer=tk.Frame(panel,bg=bg)
footer.pack(fill='x',pady=(7,0))
session=label(footer,'',mint,9)
session.config(wraplength=355,justify='left')
session.pack(side='left')
status=label(footer,'Select your links',muted,9)
status.config(wraplength=495,justify='right')
status.pack(side='right')
def show_session(caption=''):
 if caption:
  badge.config(text='●   Connected',fg=mint,bg=ui.ACTIVE)
  session.config(text=caption)
  route_badge.config(text='Full Tunnel' if getattr(proc,'full',False) else
                          'Windows' if getattr(proc,'routed',False) else 'Proxy')
 else:
  badge.config(text='●   Offline',fg=muted,bg=ui.PANEL)
  session.config(text='')
  route_badge.config(text='')
 connect_btn.config(text='Apply' if caption else 'Connect')

proc=None;events=queue.Queue();active=[];last={}
report_window=None
history_window=None

def show_history():
 global history_window
 if history_window is None or not history_window.winfo_exists():
  history_window=HistoryWindow(root)
 else:
  history_window.reload()
  history_window.deiconify()
 history_window.lift()

def save_adaptive_run(report,reason):
 try:
  key=adaptive_history.save(report.started,report.session[0],report.names,reason,
                            report.last_stats,report.timeline.points,report.timeline.routes)
 except (OSError,sqlite3.Error,ValueError):
  report.choice.config(text='Could not save local history. This timeline is still available in Link Test.')
  return
 if key is not None:
  report.choice.config(text=f'Saved locally as run #{key} · Select Test history to compare runs.')
  if history_window is not None and history_window.winfo_exists():history_window.reload()

def comparison_ready():
 return (ready and proc and proc.transport=='UDP' and
         (len(active)==2 and len(set(proc.adapters))==2 or
          len(active)==1 and getattr(proc,'direct',False)))

def show_comparison():
 global report_window
 if ready and proc and relay_session.get() and relay_box.winfo_manager() and not getattr(proc,'direct',False):
  testnote.config(text='Click Connect / Apply to start a Relay test session first.')
  return
 if report_window is None:
  if not comparison_ready():
   testnote.config(text='Connect two UDP adapters or enable Relay test session before connecting.')
   return
  report_window=LinkReport(root,begin_comparison,cancel_comparison,show_history,prefs)
 if comparison_ready() and not report_window.running and getattr(report_window,'owner',None) is not proc:
  report_window.prepare(proc.adapters,proc.caption,getattr(proc,'direct',False))
  report_window.owner=proc
 report_window.deiconify()
 report_window.lift()

def begin_comparison(code):
 if not comparison_ready() or report_window.owner is not proc or test_run:
  report_window.phase.config(text='Check the UDP connection and stop other tests first.')
  return
 target=report_window.target.current()
 report_window.prepare(proc.adapters,proc.caption,getattr(proc,'direct',False))
 if target>=0:report_window.target.current(target)
 report_window.started=datetime.now().astimezone().isoformat(' ',timespec='seconds')
 report_window.state_running(True)
 testbutton.config(state='disabled')
 try:proc.stdin.write(code);proc.stdin.flush()
 except OSError:finish_comparison('Could not start test. Check the connection.')

def cancel_comparison():
 if not proc or not proc.stdin or proc.stdin.closed:return
 try:
  proc.stdin.write(b'X');proc.stdin.flush()
  report_window.phase.config(text='Canceling and restoring link selection…')
 except OSError:finish_comparison('Disconnected')

def describe_choice(p,data):
 def names(key):return ' + '.join(p.adapters[j-1] for j in data[key]) or '—'
 return 'Download  '+names('down')+'    ·    Upload  '+names('up')

def finish_comparison(reason,data=None):
 if report_window and report_window.running:
  report_window.update_result(dict(done=reason))
  if report_window.is_direct():
   if report_window.is_stability():
    if report_window.timeline.adaptive:
     save_adaptive_run(report_window,reason)
    elif report_window.timeline.points:
     report_window.choice.config(text='View timeline to inspect individual uploads. Previous upload selection restored.')
   elif report_window.is_matrix():
    report_window.choice.config(text='Select a path next to Test for round details.')
   else:report_window.choice.config(text='Direct upload results only. Link choices unchanged.')
  elif data and 'upload_rate' in data:
   combined_fields[1].config(text=f"Last combined test   {data['upload_rate']:.2f} Mbps")
   report_window.choice.config(text='Combined upload measured. Previous link choices restored.')
  elif data and 'down' in data:
   show_combined(data)
   choice=describe_choice(proc,data)
   report_window.choice.config(text='Applied   '+choice)
   testnote.config(text=choice)
  else:report_window.choice.config(text='No new selection applied.')
  testbutton.config(state='normal')

def reset():
 global confirmed_mode,ready
 ready=False
 sharing.update('O')
 finish_comparison('Tunnel disconnected during test. Results are partial.')
 if test_run:end_test("Canceled",cancel=True)
 testnote.config(text=speed_note)
 confirmed_mode=None;refresh_modes()
 history.clear();draw()
 ping_note.config(text='Across active links')
 show_combined({})
 for val in values:val.config(text='—')
 for i in tree.get_children():
  for col in ('dlstate','ulstate','dsample','sample','down','up','ping'):tree.set(i,col,'—')
 show_session()
 sync_links()
def check_cleanup(p):
 # The child normally removes keys at handshake. Also clean up after a forced stop.
 if getattr(p,'key_temp',None):
  try:p.key_temp.cleanup()
  except OSError:messagebox.showwarning('Config cleanup','Could not remove temporary credentials in '+p.key_temp.name,parent=root)
 if not getattr(p,'routed',False):return
 def verify():
  import windows_routing
  try:
   state=windows_routing.adapter_state()
   if state in (b'up',b'busy'):jobs.put(('route-warning',p,'LinkFusion-TUN still present. Check Windows network adapters.'))
  except (OSError,sp.SubprocessError,RuntimeError):
   jobs.put(('route-warning',p,'Could not verify removal of LinkFusion-TUN.'))
 threading.Thread(target=verify,daemon=True).start()
def guard_present():
 import winreg
 try:
  with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules') as rules:
   for i in range(winreg.QueryInfoKey(rules)[1]):
    if winreg.EnumValue(rules,i)[0].startswith('LinkFusion.KillSwitch.v1.'):return True
 except OSError:pass
 return False

def stop(manual=True):
 global proc
 guarded=getattr(proc,'guarded',False)
 if proc and proc.poll() is None:
  if getattr(proc,'stop_pipe',None):proc.stdin=proc.stop_pipe
  if proc.stdin:
   if guarded and manual:
    try:proc.stdin.write(b'!');proc.stdin.flush()
    except OSError:pass
   try:proc.stdin.close()
   except OSError:pass
   try:proc.wait(timeout=(28 if guarded else 7)+(14 if getattr(proc,'full',False) else 0))
   except sp.TimeoutExpired:proc.kill();proc.wait()
  else:proc.kill();proc.wait()
 check_cleanup(proc)
 proc=None;reset();status.config(text='Stopped')
 if manual and guard_present():
  try:
   import windows_routing
   windows_routing.run_elevated('--unlock')
  except OSError:status.config(text='Kill Switch may still be on. Run LinkFusion-Recover.cmd.')
jobs=queue.Queue()
scanning=False
test_run=None
ready=False
def scan(auto=False):
 global scanning
 if scanning:return
 scanning=True
 refresh.config(state='disabled',text='Scanning…')
 def worker():
  try:jobs.put(('scan',auto,net.adapters()))
  except Exception as exc:jobs.put(('scan',auto,exc))
 threading.Thread(target=worker,daemon=True).start()

def apply_scan(auto,found):
 global scanning
 scanning=False
 refresh.config(state='normal',text='Refresh')
 if isinstance(found,Exception):
  info.config(text='Scan failed. Previous links kept. Try Refresh again.',fg='#ffce79')
  return
 previous={ip:tree.set(ip,'link') for ip in tree.get_children()}
 remember_links()
 for ip in previous:
  if ip not in found:tree.delete(ip)
 for ip,name in found.items():
  if tree.exists(ip):
   tree.set(ip,'link',name)
  else:
   tree.insert('','end',iid=ip,values=(name,ip,'—','—','—','—',chr(8212),chr(8212),chr(8212),chr(8212)))
 tree.selection_set([ip for ip,name in found.items() if prefs.selected(name)])
 remember_links()
 sync_links()
 if auto and found and not proc:start()

def sync_adaptive(*_):
 update_cost()
 if not ready or not proc or not proc.stdin or len(active)<2:return
 enabled=adaptive.get() and not test_run and (proc.transport=='UDP' or not protect.get())
 if enabled==getattr(proc,'adaptive_enabled',False):return
 try:
  proc.stdin.write(b'Y' if enabled else b'N');proc.stdin.flush()
  proc.adaptive_enabled=enabled
  proc.last_routes=None
 except (OSError,ValueError):pass

def end_test(message,cancel=False,commit=False):
 global test_run
 if test_run:
  if cancel:test_run.set()
  if test_run.attempt and proc and proc.stdin and not proc.stdin.closed:
   try:proc.stdin.write(b'Z' if commit else b'X');proc.stdin.flush()
   except OSError:message='Disconnected'
 test_run=None
 sync_adaptive()
 testbutton.config(text='Speed Test')
 testnote.config(text=message)

def speed_test(auto=False):
 global test_run
 if report_window and report_window.running:return
 if test_run:
  end_test('Canceled',cancel=True)
  return
 if not ready:
  testnote.config(text='Connect before testing')
  return
 select=proc and proc.stdin and (getattr(proc,'transport','MPTCP')=='UDP' or not protect.get()) and len(active)>1
 if auto and not select:return
 token=test_run=threading.Event()
 token.backend=getattr(proc,'backend',backend)
 token.auto=auto
 token.choice=''
 sync_adaptive()
 token.attempt=None
 token.results=set()
 testbutton.config(text='Cancel Test')
 testnote.config(text='Starting…')
 for field in result_fields:field.config(text='—')
 if select:
  try:
   proc.attempt=getattr(proc,'attempt',0)+1
   token.attempt=proc.attempt
   proc.stdin.write(b'T');proc.stdin.flush()
   testnote.config(text='Checking link combinations...')
  except OSError:end_test('Disconnected')
  return
 run_measure(token)

def run_measure(token):
 def report(kind,value):jobs.put((kind,token,value))
 threading.Thread(target=net.measure,args=(token,report),daemon=True).start()

def poll_jobs():
 while True:
  try:kind,token,value=jobs.get_nowait()
  except queue.Empty:break
  if kind=='scan':apply_scan(token,value)
  elif kind=='route-warning':
   if proc is None:status.config(text=value)
  elif token is test_run:
   if kind=='phase':testnote.config(text=['1/2   Downloading…','2/2   Uploading…'][value])
   elif kind=='result':
    idx,rate=value
    if rate>0:token.results.add(idx)
    result_fields[idx].config(text=f'{rate:.2f} Mbps')
   elif kind in ('error','done'):
    message=(token.choice or 'Completed  '+value) if kind=='done' else value[:48]
    end_test(message,commit=token.results=={0,1})
 root.after(80,poll_jobs)

def start():
 global proc,active
 try:usage_panel.refresh()
 except (OSError,sqlite3.Error) as error:
  status.config(text=f'Cannot check usage limits: {error}');return
 links=[ip for ip in tree.selection() if usage_panel.states.get(tree.set(ip,'link'))!='Limit reached']
 if not links and tree.selection():status.config(text='Daily limit reached. Open Usage to review limits.')
 if not links:return
 mp=mode.get()=='MPTCP'
 try:
  if not relay.get() or not supported:return
  selected=profiles.connection(relay.get(),mode.get())
  if selected['launcher']!=launcher:raise ValueError('Config changed. Select it again.')
 except (ValueError,OSError) as error:
  messagebox.showerror('Relay configuration',str(error),parent=root);return
 if mode.get() in ('MPTCP','UDP') and len(links)>8:status.config(text='Select up to 8 adapters.');return
 direct=mode.get()=='UDP' and launcher!='classic' and relay_session.get() and len(links)<=2
 if direct and len({tree.set(ip,'link') for ip in links})!=len(links):
  status.config(text='Select distinct adapters for the Relay test.');return
 if (mp or whole.get()) and not (pathlib.Path(os.environ['LOCALAPPDATA'])/'LinkFusionRuntime/sing/sing-box-1.14.12-windows-amd64/sing-box.exe').is_file():
  status.config(text='Windows routing needs sing-box 1.14.12. MPTCP also needs LinkFusionLab.');return
 if mp or mode.get()=='UDP':links.sort(key=lambda ip:tree.set(ip,'link').lower())
 if guard_present() and not kill_switch.get() and not getattr(proc,'guarded',False):
  status.config(text='Kill Switch active. Choose Disconnect to release it or reconnect with Kill Switch.');return
 if kill_switch.get() and not getattr(proc,'guarded',False) and not messagebox.askyesno('Kill Switch',
     'Block direct Internet on this PC if the tunnel fails? The block survives app crashes. Use Disconnect or LinkFusion-Recover.cmd to restore access.',parent=root,default='no'):return
 stop(manual=not kill_switch.get());active=links
 tun=mode.get() in ('MPTCP','UDP') and whole.get();dup=mp and protect.get()
 args=['--control'] if mode.get()!='SSH' else []
 if tun:args.append('--tun')
 if tun and full_tunnel.get():args.append('--full')
 if tun and kill_switch.get():args.append('--kill-switch')
 if dup:args.append('--protect')
 script='reconnect.py'
 status.config(text='Starting tunnel…  Approve Windows UAC when prompted.' if tun else 'Starting local proxy…')
 env=dict(os.environ,LINKFUSION_USAGE_SESSION=uuid.uuid4().hex,LINKFUSION_RELAY=selected['name'],LINKFUSION_SPEED_TEST=backend,
          LINKFUSION_SESSION_BENCH='1' if direct or backend=='Relay' else '0')
 key_temp=tempfile.TemporaryDirectory(prefix='lf-session-')
 env['LINKFUSION_KEY_TEMP']=key_temp.name
 try:proc=sp.Popen([str(pathlib.Path(sys.executable).with_name('python.exe')),str(pathlib.Path(__file__).with_name(script)),mode.get(),*args,*links],env=env,stdout=sp.PIPE,stderr=sp.DEVNULL,stdin=sp.PIPE,creationflags=sp.CREATE_NO_WINDOW)
 except OSError as error:
  key_temp.cleanup()
  status.config(text=f'Cannot start tunnel: {error}')
  return
 usage_panel.session=env['LINKFUSION_USAGE_SESSION']
 if not args:proc.stop_pipe,proc.stdin=proc.stdin,None
 proc.key_temp=key_temp
 proc.backend=backend
 proc.direct=direct
 proc.transport=mode.get()
 proc.routed=tun
 proc.full='--full' in args
 proc.guarded='--kill-switch' in args
 proc.auto_select=auto_select.get() and not direct and not dup and len(links)>1 and proc.stdin is not None
 proc.adapters=[tree.set(ip,'link') for ip in links]
 name=relay.get()+' / '+mode.get()+('  /  Stability' if dup else '  /  Speed' if mp else '')+('  /  Windows' if tun else '  /  Proxy')
 if direct:name+='  /  Relay test session'
 if '--full' in args:name+='  /  Full Tunnel'
 if proc.guarded:name+='  /  Kill Switch'
 proc.caption=name
 refresh_modes()
 def watch(p):
  for line in p.stdout:events.put((p,name,line))
 threading.Thread(target=watch,args=(proc,),daemon=True).start()
def tick():
 global proc,confirmed_mode,ready
 while not events.empty():
  p,name,line=events.get()
  if p is not proc:continue
  if line.startswith(b'retry '):
   _,attempt,seconds=line.decode().split()
   if ready:
    ready=False
    finish_comparison('Connection lost. Results are partial.')
    if test_run:end_test('Canceled on connection loss',cancel=True)
    p.auto_select=False
    p.adaptive_enabled=False
    for ip in active:
     if tree.exists(ip):
      tree.set(ip,'state','Retrying')
      for col in ('down','up','ping'):tree.set(ip,col,'-')
    tree.redraw()
    for val in values:val.config(text='-')
   badge.config(text='Reconnecting',fg=ui.GOLD,bg=ui.PANEL)
   wait=f'in {seconds}s' if seconds!='0' else 'now'
   guard='   |   Kill Switch on' if p.guarded else ''
   status.config(text=f'Reconnecting {wait}   |   Attempt {attempt}{guard}   |   Disconnect to cancel')
   continue
  if line.startswith(b'hotspot-devices '):
   try:sharing.devices(json.loads(line.split(b' ',1)[1]))
   except (ValueError,TypeError,KeyError):sharing.devices({})
   continue
  if line.startswith(b'hotspot '):
   sharing.update(line[8:].strip().decode('ascii',errors='replace'))
   continue
  if line.startswith(b'comparison '):
   data=json.loads(line[11:])
   if report_window and report_window.running:
    if 'done' in data:finish_comparison(data['done'],data)
    else:report_window.update_result(data)
   continue
  if line.startswith(b'adaptive-error '):
   adaptive.set(False)
   testnote.config(text=line[15:].strip().decode())
   continue
  if line.startswith(b'selection '):
   _,attempt,event,*detail=line.decode(errors='replace').strip().split(' ',3)
   message=detail[0] if detail else ''
   if test_run and str(test_run.attempt)==attempt:
    if event=='error':end_test(message)
    elif event=='testing':testnote.config(text='Testing  '+message)
    elif event=='calibrated':
     result=json.loads(message)
     show_combined(result)
     test_run.choice=describe_choice(p,result)
     if test_run.auto:end_test(test_run.choice,commit=True)
     else:run_measure(test_run)
   elif event=='error' and message=='Relay did not confirm reset':
    testnote.config(text=message)
   continue
  if not ready and line.startswith(b'{'):continue
  if line.startswith(b'failed '):
   p.failure=line[7:].decode(errors='replace').strip()
   continue
  if line.startswith(b'ready'):
   ready=True;sync_links();sharing.render()
   if '--speed-test' in sys.argv:
    sys.argv.remove('--speed-test')
    root.after(3500,lambda: speed_test() if ready and not test_run else None)
   elif p.auto_select:speed_test(auto=True)
   else:sync_adaptive()
   show_session(name);status.config(text='Connected    ·    127.0.0.1:18765    ·    Live rates updated every second')
   continue
  try:
   if line.startswith(b'{'):d=json.loads(line)
   else:
    rates=list(map(float,line.split()));d=dict(total=[sum(rates),0],down=rates,up=[0]*len(rates),ping=[None]*len(rates))
   if d.get('protected') is not None:
    confirmed=d['protected']
    if confirmed_mode!=confirmed:confirmed_mode=confirmed;refresh_modes()
    show_session(name.replace('  /  Speed' if confirmed else '  /  Stability',
                              '  /  Stability' if confirmed else '  /  Speed',1))
    if confirmed==protect.get():
     status.config(text='Stability on   ·   Extra data usage on every link   ·   4 Mbps cap' if confirmed else 'Speed mode   ·   127.0.0.1:18765    ·    Updated every second')
   valid=[x for x in d['ping'] if x is not None]
   routes=d.get('routes')
   if (routes and not test_run and
       not (report_window and report_window.running) and routes!=getattr(p,'last_routes',None)):
    p.last_routes=routes
    testnote.config(text=('Trying   ' if routes['trial'] else '')+describe_choice(p,routes))
   for i,ip in enumerate(active):
    if not tree.exists(ip):continue
    if ip in tree.selection() and line.startswith(b'{'):
     tree.set(ip,'state','Retrying' if d['ping'][i] is None else 'Active')
    alert=usage_panel.states.get(tree.set(ip,'link'))
    if alert:tree.set(ip,'state','Capped' if alert=='Limit reached' else '90% used')
    if 'dsamples' in d:
     sample=d['dsamples'][i]
     tree.set(ip,'dsample','-' if sample is None else 'Timeout' if not sample else f'{sample:.2f}')
    if 'samples' in d:
     sample=d['samples'][i]
     tree.set(ip,'sample','-' if sample is None else 'Timeout' if not sample else f'{sample:.2f}')
    if 'directions' in d:
     for field,value in zip(('dlstate','ulstate'),d['directions'][i]):tree.set(ip,field,value)
    for col in ['up','down','ping']:
     v=d[col][i]
     tree.set(ip,col,('No reply' if line.startswith(b'{') else '—') if v is None else str(v) if col=='ping' else '—' if col=='up' and not line.startswith(b'{') else f'{v:.2f}')
   vals=[f'{x:.2f}' for x in d['total']]+[str(min(valid)) if valid else '—']
   if not line.startswith(b'{'):vals[1]='—'
   for w,v in zip(values,vals):w.config(text=v)
   fastest=d['ping'].index(min(valid)) if valid else None
   ping_note.config(text=p.adapters[fastest] if fastest is not None and fastest<len(getattr(p,'adapters',())) else 'Across active links')
   tree.redraw()
   history.append(d['total']);draw()
  except (ValueError,KeyError,IndexError):continue
 if proc and proc.poll()!=None:
  reason=getattr(proc,'failure','Disconnected. Check adapters, UAC or %LOCALAPPDATA%/LinkFusion/logs')
  if getattr(proc,'guarded',False) and guard_present():reason='Kill Switch active. Reconnect or click Disconnect to restore direct Internet.'
  check_cleanup(proc)
  proc=None;reset();status.config(text=reason)
 root.after(250,tick)
disconnect_btn=ttk.Button(bar,text='Disconnect',command=stop,style='Danger.TButton',cursor='hand2')
disconnect_btn.pack(side='right')
connect_btn=ttk.Button(bar,text='Connect',command=start,state='disabled',style='Primary.TButton',cursor='hand2')
connect_btn.pack(side='right',padx=8)
route_badge=label(bar,'',mint,10,True)
route_badge.pack(side='right',padx=6)
refresh=ttk.Button(linksbar,text='Refresh',command=scan,style='Compact.TButton',cursor='hand2')
refresh.pack(side='left')
usage_panel=UsagePanel(root,linksbar,lambda:[tree.set(ip,'link') for ip in tree.get_children()])
ttk.Button(linksbar,text='Link Test',command=show_comparison,style='Compact.TButton',cursor='hand2').pack(side='right')
testbutton=ttk.Button(linksbar,text='Speed Test',command=speed_test,style='Compact.TButton',cursor='hand2')
testbutton.pack(side='right',padx=8)
def share_connection():
 if ready and getattr(proc,'full',False) and proc.poll() is None:return proc
sharing=Sharing(root,sharing_slot,share_connection)
result_fields=[]
for title,color in [('↓',mint),('↑',sky)]:
 label(testpanel,title,color,11,True).pack(side='left')
 field=label(testpanel,'—',color,10,True);field.config(width=11)
 field.pack(side='left',padx=(3,5));result_fields.append(field)
speed_note=''
testnote=label(testpanel,speed_note,muted,9)
testnote.config(wraplength=560,justify='left')
testnote.pack(side='left',padx=5)
peak=label(testpanel,'',muted,9)
peak.config(textvariable=graph.peak)
peak.pack(side='right')
root.minsize(940,535)
poll_jobs()
for var in controls.values():var.trace_add('write',save_choices)
adaptive.trace_add('write',sync_adaptive)
mode.trace_add('write',refresh_modes)
whole.trace_add('write',refresh_modes)
full_tunnel.trace_add('write',refresh_modes)
kill_switch.trace_add('write',refresh_modes)
relay.trace_add('write',relay_changed)
relay_changed()
root.protocol('WM_DELETE_WINDOW',lambda:(remember_links(),stop(manual=False),root.destroy()))
if guard_present():status.config(text='Kill Switch active. Choose Disconnect to restore direct Internet.')
root.after(100,lambda:scan('--connect' in sys.argv))
tick();root.mainloop()
