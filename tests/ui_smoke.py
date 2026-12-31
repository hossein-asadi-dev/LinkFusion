import pathlib,io,sys,time,os,tempfile
sandbox=tempfile.TemporaryDirectory()
os.environ.update(LOCALAPPDATA=sandbox.name,LINKFUSION_RELAY='')
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"client"))
__file__=str(pathlib.Path(sys.path[0])/'LinkFusion.pyw')
s=pathlib.Path(__file__).read_text(encoding='utf-8-sig')
exec(s.split('root.after(100,lambda:scan')[0])
root.withdraw();root.update_idletasks()
print(root.winfo_reqwidth(),root.winfo_reqheight(),root.winfo_screenheight())
assert relay.get()=='' and not picker['values']
assert quick_import.winfo_manager()=='pack'
assert connect_btn.instate(['disabled']) and not supported
from test_profiles import identity,certificate
from unittest.mock import patch
def fail_dialog(title,message,**kwargs):
 raise AssertionError((title,message))
messagebox.showerror=fail_dialog
mode.set('MPTCP')
show_history()
assert not history_window.entries and 'No saved tests' in history_window.hint['text']
assert history_window.delete.instate(['disabled'])
assert history_window.export_button.instate(['disabled'])
history_window.destroy()
assert choices[False][2]['text'].endswith('SELECTED')
from types import SimpleNamespace
dashboard_errors=[]
def record_callback_error(kind,error,trace):
 import traceback
 dashboard_errors.append(''.join(traceback.format_exception(kind,error,trace)))
root.report_callback_exception=record_callback_error
root.geometry('940x550')
root.attributes('-alpha',0)
root.deiconify()
root.update()
assert workspace.yview()[1]-workspace.yview()[0]<1
workspace.yview_moveto(1)
root.update()
assert workspace.yview()[1]==1 and status.winfo_ismapped()
assert choices[False][0].winfo_rooty()>=root.winfo_rooty()
workspace.yview_moveto(0)
root.withdraw()
root.geometry('')

class Test:
 stdin=io.BytesIO()
 def poll(self):return None
sharing.open()
assert sharing.action['state']=='disabled'
proc=Test()
ready=True
sharing.render()
assert sharing.action['state']=='disabled'
proc.full=True
sharing.render()
assert sharing.action['state']=='normal'
sharing.action.invoke()
key=sharing.key
assert len(key)==32 and proc.stdin.getvalue()==b'H'+key.encode()
assert not sharing.password.get()
assert sharing.qr_button['state']=='disabled'
events.put((proc,'UDP / Windows',b'hotspot 2\n'))
tick()
assert sharing.name.get()=='LinkFusion-'+key[:8]
assert sharing.password.get()==key[8:] and sharing.secret['show']=='*'
assert '2 connected' in sharing.badge['text']
devices = [dict(mac='02:00:00:00:00:01', name='Phone', ip='192.168.137.2',
                down=1500000, up=500000, rx=8.5, tx=2.3),
           dict(mac='02:00:00:00:00:02', name='Tablet', ip='192.168.137.3')]
report = dict(rows=devices, gateway='192.168.137.1', missing=True)
events.put((proc,'UDP / Windows',b'hotspot-devices '+json.dumps(report).encode()))
tick()
rows = sharing.table.tree
assert len(rows.get_children()) == 2
assert rows.item(devices[0]['mac'], 'values')[-1] == '2.00 MB'
rows.selection_set(devices[0]['mac'])
sharing.web_status()
assert sharing.web['state'] == 'normal'
with patch('hotspot.WebProxy') as web:
 from hotspot_proxy import Statistics
 web.return_value.stats = Statistics()
 web.return_value.gateway, web.return_value.port = '192.168.137.1', 12345
 sharing.web.invoke()
 assert 'http://192.168.137.1:12345/' in sharing.web_note['text']
 assert 'HTTPS with data' in sharing.web_counts['text']
 web.assert_called_once_with('192.168.137.1', '192.168.137.2', devices[0]['mac'])
 sharing.web.invoke()
 web.return_value.close.assert_called_once()
sharing.qr_button.invoke()
assert sharing.qr_image.width()==sharing.qr_image.height()>=222
assert sharing.secret['show']=='*' and sharing.qr_button['text']=='Hide QR'
sharing.update('3')
assert not sharing.report and not rows.get_children()
assert sharing.qr_image is not None
sharing.qr_button.invoke()
assert sharing.qr_image is None and not sharing.qr_view['image']
sharing.qr_button.invoke()
sharing.toggle()
assert sharing.secret['show']==''
sharing.hide()
assert sharing.qr_image is None and not sharing.password.get()
sharing.open()
assert sharing.qr_button['text']=='Show QR'
sharing.qr_button.invoke()
assert sharing.qr_image is not None
assert sharing.secret['show']=='*'
sharing.action.invoke()
assert proc.stdin.getvalue().endswith(b'J') and sharing.key is None
assert sharing.qr_image is None and sharing.qr_button['state']=='disabled'
sharing.update('1')
assert sharing.state=='Q' and not sharing.password.get()
sharing.update('O')
assert sharing.action['text']=='Start sharing'
sharing.action.invoke()
assert sharing.key!=key
sharing.update('0')
sharing.qr_button.invoke()
assert sharing.qr_image is not None
sharing.update('B')
assert sharing.qr_image is None
assert sharing.key is None and not sharing.password.get()
sharing.update('O')
sharing.hide()
proc.full=False
proc.stdin=io.BytesIO()
for k in (True,False):
 choose(k)
 assert choices[k][2]['text']=='PENDING'
 events.put((proc,'MPTCP / Windows',json.dumps(dict(protected=k,down=[],up=[],ping=[],total=[0,0])).encode()))
 tick()
 assert choices[k][2]['text'].endswith('ACTIVE')
assert proc.stdin.getvalue()==b'RB'
mode.set('UDP');assert not mode_area.winfo_manager()
mode.set('MPTCP');assert mode_area.winfo_manager()
proc=None
ready=False
assert radios['SSH'].instate(['disabled'])
sample=assets.parent/'profiles'/'office.json'
with patch.object(filedialog,'askopenfilename',return_value=str(sample)):
 import_profile()
assert relay.get()=='Office' and 'Office' in picker['values']
assert not supported and connect_btn.instate(['disabled'])
assert not quick_import.winfo_manager()
assert (profiles.root()/'selected.txt').read_text()=='office'
assert profile_menu.entrycget(1,'state')=='normal'
editor=open_editor(True)
editor.fields['name'].set('Branch')
editor.fields['udp_port'].set('19555')
editor.fields['server'].set('192.0.2.1')
files=identity()
for key,value in files.items():
 path=pathlib.Path(sandbox.name)/key
 path.write_text(value)
 with patch.object(filedialog,'askopenfilename',return_value=str(path)):
  editor.browse(key)
assert set(editor.keys)==set(files)
editor.submit()
assert relay.get()=='Branch' and 'Office' not in picker['values']
assert profiles.load('Branch')['udp_port']==19555
output=pathlib.Path(sandbox.name)/'out.json'
password='local test passphrase'
with patch.object(filedialog,'asksaveasfilename',return_value=str(output)),patch('tkinter.simpledialog.askstring',return_value=password):
 export_profile('encrypted')
assert profiles.read(output,password)==profiles.load('Branch')
with patch.object(messagebox,'askyesno',side_effect=[False,True]):
 delete_profile()
 assert relay.get()=='Branch'
 delete_profile()
assert 'Branch' not in picker['values'] and relay.get()==''
assert profile_menu.entrycget(1,'state')=='disabled'
with patch.object(filedialog,'askopenfilename',return_value=str(output)),patch('tkinter.simpledialog.askstring',return_value=password):
 import_profile()
assert relay.get()=='Branch' and supported==['UDP'] and mode.get()=='UDP'
with patch.object(root,'clipboard_clear') as clear,patch.object(root,'clipboard_append') as copy:
 with patch.object(messagebox,'askyesno',return_value=False):
  copy_profile()
 assert not clear.called and not copy.called
 with patch.object(messagebox,'askyesno',return_value=True):
  copy_profile()
 copied=copy.call_args.args[0]
 assert copied.startswith('linkfusion://')
with patch.object(filedialog,'asksaveasfilename',return_value=str(output)),patch.object(messagebox,'askyesno',return_value=True):
 export_profile()
assert profiles.read(output)==profiles.load('Branch')
with patch.object(messagebox,'askyesno',return_value=True):
 delete_profile()
assert not relay.get()
dialog=TextImport(root,select_profile)
with patch.object(dialog,'clipboard_get',return_value=copied):
 dialog.paste()
dialog.submit()
assert relay.get()=='Branch' and supported==['UDP']
# Activation prompts for a separate file and preserves the split on re-export.
import config_keys
envelope,secret=config_keys.split_config(dict(profiles.load('Branch'),name='personal'))
profiles.write_json(output,envelope)
keyfile=pathlib.Path(sandbox.name)/'sample.lfkey'
keyfile.write_text(secret)
with patch.object(filedialog,'askopenfilename',side_effect=[str(output),'']):
 import_profile()
assert relay.get()=='Branch' and not profiles.saved_path('personal').exists()
with patch.object(filedialog,'askopenfilename',side_effect=[str(output),str(keyfile)]):
 import_profile()
assert relay.get()=='Personal' and activated
assert profile_menu.entrycget('Edit config…','state')=='disabled'
assert profile_menu.entrycget('Export encrypted config…','state')=='disabled'
with patch.object(filedialog,'asksaveasfilename',return_value=str(output)):
 export_profile()
assert profiles.read_object(output)==envelope
source=pathlib.Path(sandbox.name)
(source/'server.txt').write_text('192.0.2.1')
with patch.object(filedialog,'askdirectory',return_value=str(source)):
 editor=open_editor(folder=True)
assert editor.keys==files and editor.fields['server'].get()=='192.0.2.1'
editor.fields['name'].set('Travel')
editor.submit()
assert relay.get()=='Travel' and launcher=='restricted'
profiles.save(dict(profiles.load('travel'),name='classic',launcher='classic',keys=files|certificate()))
relay.set('Classic')
assert radios['SSH'].instate(['!disabled']) and routing.instate(['!disabled'])
whole.set(True)
mode.set('SSH')
assert not whole.get() and routing.instate(['disabled'])
mode.set('UDP')
whole.set(True)
assert routing.instate(['!disabled']) and '443' in route_note['text']
assert full_box.instate(['!disabled']) and kill_box.instate(['disabled'])
full_tunnel.set(True)
assert kill_box.instate(['!disabled']) and 'IPv6' in route_note['text']
kill_switch.set(True)
assert 'Disconnect' in route_note['text']
whole.set(False)
assert not full_tunnel.get() and not kill_switch.get()
assert full_box.instate(['disabled']) and kill_box.instate(['disabled'])
mode.set('MPTCP')
def wait_for(predicate):
 deadline=time.monotonic()+3
 while not predicate():
  root.update();time.sleep(.01)
  assert time.monotonic()<deadline
def delayed():
 time.sleep(.45)
 return {f'10.0.{i}.1':f'Net {i}' for i in range(3)}
net.adapters=delayed
beats=[]
scan()
root.after(50,lambda:beats.append(scanning))
wait_for(lambda:not scanning)
assert beats==[True] and len(tree.selection())==3
usage_panel.open()
root.update()
assert len(usage_panel.table.get_children())==3
usage_panel.table.selection_set('Net 0')
root.update()
usage_panel.limit.set('1')
usage_panel.save()
assert usage_panel.caps['Net 0']==1000000
from usage import Usage
sample_meter=Usage(['Net 0'],'UDP',usage_panel.path,background=False)
sample_meter.record(0,up=900000)
sample_meter.close()
usage_panel.refresh()
assert usage_panel.states['Net 0']=='Near limit'
usage_panel.limit.set('0')
usage_panel.save()
assert not usage_panel.states['Net 0']
usage_panel.window.destroy()
active=list(tree.selection());ready=True
tree.focus('10.0.1.1')
toggle(SimpleNamespace(keysym='space'))
assert tree.set('10.0.1.1','state')=='Will drop'
assert tree.set('10.0.0.1','state')=='Active'
assert tree.item('10.0.1.1','image')!=tree.item('10.0.0.1','image')
ready=False
scan();scan();wait_for(lambda:not scanning)
assert len(tree.selection())==2
assert auto_select.get() and '12 MB' in cost_label['text']
auto_select.set(False)
assert '12 MB' not in cost_label['text']
auto_select.set(True)
def fake_test(cancel,emit):
 emit('phase',0);emit('result',(0,12.34));emit('result',(1,5.67));emit('done','12:00')
net.measure=fake_test
ready=True
speed_test();wait_for(lambda:test_run is None)
assert result_fields[1]['text']=='5.67 Mbps'
speed_test();speed_test();assert testnote['text']=='Canceled'
proc=Test()
proc.stdin=io.BytesIO()
proc.transport='UDP'
proc.adapters=['Ethernet 2','Wi-Fi']
proc.caption='Demo / UDP / Windows'
active=list(tree.selection())
proc.auto_select=True
ready=False
events.put((proc,proc.caption,b'ready'))
tick()
assert test_run.auto and proc.stdin.getvalue()==b'T'
assert badge['text'].endswith('Connected') and session['text']==proc.caption
events.put((proc,proc.caption,b'selection 1 calibrated {"down":[1,2],"up":[2],"combined":[10.34,3.8]}'))
tick()
assert test_run is None and 'Ethernet 2 + Wi-Fi' in testnote['text']
assert testnote['text'].endswith('Upload  Wi-Fi')
assert proc.stdin.getvalue()==b'TZY'
assert combined_fields[0]['text'].endswith('10.34 Mbps')
assert combined_fields[1]['text'].endswith('3.80 Mbps')
for trial in (True,False):
 data=dict(total=[0,0],down=[0,0],up=[0,0],ping=[45,6],routes=dict(down=[2],up=[1,2],trial=trial))
 events.put((proc,proc.caption,json.dumps(data).encode()))
 tick()
 assert testnote['text'].startswith('Trying')==trial
 assert testnote['text'].endswith('Upload  Ethernet 2 + Wi-Fi')
 assert values[0]['text']=='0.00' and combined_fields[0]['text'].endswith('10.34 Mbps')
proc.guarded=True
events.put((proc,proc.caption,b'retry 1 3'))
tick()
assert not ready and 'Reconnecting' in badge['text'] and '3s' in status['text']
assert 'Kill Switch' in status['text'] and not proc.auto_select
events.put((proc,proc.caption,b'ready'))
tick()
assert ready and not test_run and badge['text'].endswith('Connected')
proc.guarded=False
events.put((proc,proc.caption,json.dumps(data).encode()))
tick()
assert ping_note['text']=='Wi-Fi'
root.deiconify()
root.update()
cell=tree.labels[(active[0],'down')]
cell.event_generate('<Button-1>',x=5,y=5)
root.update()
assert active[0] not in tree.selection() and tree.set(active[0],'state')=='Will drop'
cell.event_generate('<Button-1>',x=5,y=5)
root.update()
assert active[0] in tree.selection() and tree.set(active[0],'state')=='Active'
root.withdraw()
graph.inspect(SimpleNamespace(x=graph.right))
assert graph.find_withtag('cursor') and '0.00 Mbps' in graph.peak.get()
graph.clear(None)
assert not graph.find_withtag('cursor')
speed_test()
events.put((proc,proc.caption,b'selection 1 calibrated {}'))
events.put((proc,proc.caption,b'selection 2 testing Download 1+2'))
tick()
assert test_run.attempt==2 and testnote['text']=='Testing  Download 1+2'
events.put((proc,proc.caption,b'selection 2 calibrated {"down":[1],"up":[1,2]}'))
tick()
wait_for(lambda:test_run is None)
assert testnote['text'].endswith('Upload  Ethernet 2 + Wi-Fi')
assert proc.stdin.getvalue()==b'TZYYNTZY'
speed_test(auto=True)
speed_test()
assert proc.stdin.getvalue()==b'TZYYNTZYNTXY'
def partial(cancel,emit):
 emit('result',(0,1.23))
 emit('error','Upload timed out')
net.measure=partial
speed_test()
events.put((proc,proc.caption,b'selection 4 calibrated {"down":[1],"up":[2]}'))
tick()
wait_for(lambda:test_run is None)
assert testnote['text']=='Upload timed out' and proc.stdin.getvalue().endswith(b'NTXY')
adaptive.set(False)
assert proc.stdin.getvalue().endswith(b'N')
adaptive.set(True)
assert proc.stdin.getvalue().endswith(b'NY')
proc.stdin=io.BytesIO()
show_comparison()
report_window.duration.current(1)
with patch.object(messagebox,'askokcancel',side_effect=[False,True]):
 report_window.clicked()
 assert not report_window.running
 report_window.clicked()
assert proc.stdin.getvalue()==b'C'
for i,rate in enumerate((2,3,4.5)):
 data=dict(row=i,rate=rate,count=2,both=i==2,up=False)
 events.put((proc,'',b'comparison '+json.dumps(data).encode()))
tick()
assert '+50%' in report_window.gain['text']
report_window.update_result(dict(share=[65,35],retries=5,ack_ms=16))
assert report_window.split.winfo_manager()=='grid'
assert float(report_window.split_fill.place_info()['relwidth'])==.65
report_window.update_result(dict(bulk=True,rerouted=4096))
assert '4.0 KiB' in report_window.download['text']
report_window.hide()
assert proc.stdin.getvalue()==b'CX'
finish_comparison('Canceled')
assert not report_window.running and testbutton.instate(['!disabled'])
report_window.state_running(True)
events.put((proc,'',b'comparison {"done":"Complete","down":[1,2],"up":[2],"combined":[11.1,3.5]}'))
tick()
assert combined_fields[0]['text'].endswith('11.10 Mbps')
assert 'Download  Ethernet 2 + Wi-Fi' in report_window.choice['text']
assert report_window.choice['text'].endswith('Upload  Wi-Fi')
report_window.duration.current(0)
report_window.size_box.current(1)
report_window.update_cost()
assert '36 MB' in report_window.cost['text']
report_window.size_box.current(2)
report_window.update_cost()
assert '66 MB' in report_window.cost['text']
report_window.duration.current(3)
report_window.update_cost()
assert '10 MB' in report_window.cost['text']
report_window.clicked()
assert report_window.running and report_window.size_box.instate(['disabled'])
assert proc.stdin.getvalue().endswith(b'm')
report_window.update_result(dict(share=[30,70],retries=3,ack_ms=25))
assert 'Wi-Fi 70%' in report_window.details['text']
events.put((proc,'',b'comparison {"done":"Complete","upload_rate":12.2}'))
tick()
assert combined_fields[1]['text'].endswith('12.20 Mbps')
assert combined_fields[0]['text'].endswith('11.10 Mbps')
relay.set('Travel')
relay_session.set(True)
assert relay_box.winfo_manager() and auto_box.instate(['disabled'])
show_comparison()
assert 'Connect / Apply' in testnote['text']
proc.direct=True
report_window.owner=None
show_comparison()
assert report_window.is_direct()
report_window.size_box.current(1)
report_window.update_cost()
assert '10 MB' in report_window.cost['text']
report_window.clicked()
assert proc.stdin.getvalue().endswith(b'1')
assert report_window.running
for count,speed in [(1,10.),(4,12.)]:
 rows=[dict(mbps=speed*x,ack_ms=43,count=10,retries=4,retry_pct=2.,recovered=0) for x in (.3,.7)]
 result=dict(direct=dict(streams=count,rate=speed,lanes=rows,reorder=None))
 events.put((proc,'',b'comparison '+json.dumps(result).encode()))
events.put((proc,'',b'comparison {"done":"Complete"}'))
tick()
assert '+20.0%' in report_window.gain['text']
assert 'unavailable' in report_window.probes['text']
assert '4 (2.00%)' in report_window.probes['text']
assert '12.00 Mbps' in report_window.cells[2][2]['text']
assert 'Wi-Fi' in report_window.download['text']
assert not report_window.running
assert combined_fields[1]['text'].endswith('12.20 Mbps')
report_window.duration.set('Relay · Each + both')
report_window.reset_table()
assert '30 MB' in report_window.cost['text']
assert report_window.cells[2][0]['text']=='Combined'
report_window.clicked()
assert proc.stdin.getvalue().endswith(b'q')
assert report_window.running
for i, speeds in enumerate(((4,5),(10,12),(12,15))):
 for count,rate in zip((1,4),speeds):
  issue='Failover' if (i,count)==(0,1) else ''
  result=dict(direct=dict(path=i,streams=count,rate=rate,lanes=rows,reorder=None,issue=issue))
  events.put((proc,'',b'comparison '+json.dumps(result).encode()))
events.put((proc,'',b'comparison {"done":"Complete"}'))
tick()
assert report_window.cells[0][1]['text']=='4.00 *'
assert '4×  +25.0%' in report_window.gain['text']
assert '1×' not in report_window.gain['text']
assert report_window.target.current()==2
report_window.target.current(0)
report_window.show_path()
assert 'Failover' in report_window.probes['text']
assert 'Wi-Fi' not in report_window.probes['text']
report_window.duration.set('Relay · Stability')
report_window.reset_table()
assert report_window.limits.winfo_manager() and not report_window.size_box.winfo_manager()
assert (report_window.minutes.get(),report_window.budget.get())==('10','20')
report_window.minutes.set('30')
for invalid in ('','0','1.5','10001'):
 report_window.budget.set(invalid)
 report_window.clicked()
 assert not report_window.running
report_window.budget.set('12')
report_window.clicked()
assert report_window.running and report_window.budget.instate(['disabled'])
assert proc.stdin.getvalue().endswith(b'S003000012')
stats=dict(elapsed=65,seconds=1800,wire=2100000,limit=12000000,reserved=1800000,
           passed=6,failed=1,speeds=[2,4,6],lanes=[
           dict(count=2,delay=.1,pushes=100,retries=4,switches=1,switch_ms=230,recovered=30,wire=600000),
           dict(count=1,delay=.02,pushes=300,retries=0,switches=0,switch_ms=0,recovered=0,wire=1500000)])
events.put((proc,'',b'comparison '+json.dumps(dict(stability=stats)).encode()))
tick()
assert '4.00%' in report_window.cells[0][2]['text']
assert '0.60 MB' in report_window.cells[0][1]['text']
assert '1.00%' in report_window.cells[2][2]['text']
assert '01:05' in report_window.gain['text'] and '2.10 / 12 MB' in report_window.gain['text']
assert '0.23 s' in report_window.download['text']
report_window.clicked()
assert proc.stdin.getvalue().endswith(b'X')
finish_comparison('Canceled')
assert '1 failed' in report_window.details['text'] and not report_window.running
assert report_window.budget.instate(['!disabled'])
assert not adaptive_history.runs()  # Periodic mode isn't Adaptive load.
report_window.target.set('Adaptive load')
report_window.show_path()
assert 'Continuous' in report_window.choice['text']
report_window.clicked()
assert proc.stdin.getvalue().endswith(b'V003000012')
chart=report_window.timeline
assert chart.adaptive and report_window.charts.instate(['disabled'])
for second,speed in [(1,10),(41,2),(61,None),(103,8)]:
 if second==41:
  report_window.update_result(dict(route=dict(time=40,action='Trial',group=[2],reason='Link 1 share 5%')))
 links=[dict(speed=3,retry=1.5,ack=80,share=30),dict(speed=7,retry=None,ack=40,share=70)]
 report_window.update_result(dict(point=dict(start=second-1,time=second,size=1000000,rate=speed,
                                              links=links,rerouted=second==103)))
assert report_window.charts.instate(['!disabled'])
report_window.charts.invoke()
chart.draw()
assert len(chart.plots)==4 and 'Rerouted' in chart.status['text']
chart.lowest()
assert chart.index()==1 and 'Trial' in chart.status['text'] and 'Wi-Fi' in chart.status['text']
assert 'share 5%' in chart.reason['text']
assert '-80.0%' in chart.status['text']
assert chart.nearest(chart.x(42))==1
chart.zoom.set(True)
chart.draw()
assert chart.start==11
chart.step(1)
assert 'Failed' in chart.status['text']
chart.latest()
assert chart.index()==3 and chart.start==43
chart.jump(None)
assert chart.index()==1 and 'Trial' in chart.decisions.get()
report_window.update_result(dict(route=dict(time=104,action='Weight 85%',group=[1],reason='KCP retries 4.00%')))
report_window.update_result(dict(point=dict(start=103,time=105,size=100000,rate=4,links=links,
                                           weights=[85,100],rerouted=False)))
chart.latest()
assert 'KCP retries 4.00%' in chart.reason['text'] and '85%' in chart.reason['text']
report_window.update_result(dict(point=dict(start=105,time=106,size=66000,rate=.1,links=links,rerouted=False)))
chart.latest()
assert 'excluded' in chart.reason['text'] and 'vs previous' not in chart.status['text']
chart.lowest()
assert chart.index()==1
report_window.update_result(dict(stability=dict(stats,passed=5,failed=1,excluded=1,elapsed=106,
                                                speeds=[2,6,10])))
finish_comparison('Stopped at data limit')
assert len(chart.points)==6 and 'Saved locally as run #1' in report_window.choice['text']
assert len(adaptive_history.runs())==1
report_window.history_button.invoke()
assert history_window.selected()==[1]
replay=history_window.view()
assert replay is not chart and replay.points==chart.points and replay.routes==chart.routes
replay.lowest()
assert replay.index()==1 and 'share 5%' in replay.reason['text']
replay.destroy()
for rate in (8,9):
 report_window.clicked()
 report_window.update_result(dict(point=dict(start=0,time=1,size=1000000,rate=rate,links=links,rerouted=False)))
 report_window.update_result(dict(stability=dict(stats,passed=1,failed=0,elapsed=1,speeds=[rate]*3)))
 finish_comparison('Duration reached')
assert history_window.selected()==[2,3]
history_window.listing.selection_set(['1','2','3'])
history_window.compare()
assert len(history_window.details['columns'])==4
mean_row=next(item for item in history_window.details.get_children()
              if history_window.details.set(item,'metric')=='Mean Mbps')
assert '+50.0%' in history_window.details.set(mean_row,'run3')
assert history_window.open.instate(['disabled'])
history_window.listing.selection_set(['1','3'])
history_window.compare()
assert history_window.export_button.instate(['!disabled'])
output=pathlib.Path(sandbox.name)/'results.json'
with patch.object(filedialog,'asksaveasfilename',return_value=''):
 history_window.export_button.invoke()
assert not output.exists()
password='local test passphrase'
with patch.object(filedialog,'asksaveasfilename',return_value=str(output)),patch('tkinter.simpledialog.askstring',return_value=password):
 history_window.export_button.invoke()
exported=json.loads(output.read_text(encoding='utf8'))
assert [r['id'] for r in exported['runs']]==[1,3]
assert exported['runs'][0]['decisions'][1]['reason']=='KCP retries 4.00%'
assert len(exported['runs'][0]['samples'])==6 and 'Exported 2' in history_window.hint['text']
assert history_window.selected()==[1,3]
with patch.object(filedialog,'asksaveasfilename',return_value=str(output.with_suffix('.txt'))), \
     patch.object(messagebox,'showerror') as error:
 history_window.export_button.invoke()
 error.assert_called_once()
history_window.destroy()
report_window.clicked()
report_window.update_result(dict(point=dict(start=0,time=1,size=1000000,rate=9,links=links,rerouted=False)))
with patch.object(adaptive_history,'save',side_effect=sqlite3.OperationalError('read only')):
 finish_comparison('Canceled')
assert 'Could not save' in report_window.choice['text'] and chart.points
assert not report_window.running and testbutton.instate(['!disabled'])
proc.adapters=['Wi-Fi']
active=active[:1]
report_window.owner=None
show_comparison()
assert report_window.is_direct() and len(report_window.duration['values'])==4
assert 'Relay · Stability' in report_window.duration['values'] and report_window.size_box.winfo_manager()
assert report_window.cells[1][0]['text']==''
assert not chart.points and not report_window.charts.winfo_manager()
report_window.duration.set('Relay · Stability')
report_window.reset_table()
assert report_window.target.instate(['disabled']) and report_window.target.get()=='Periodic'
proc=None
show_history()
assert len(history_window.entries)==3
with patch.object(messagebox,'askyesno',return_value=False):
 history_window.remove()
assert len(adaptive_history.runs())==3
with patch.object(messagebox,'askyesno',return_value=True):
 history_window.remove()
assert history_window.selected()==[1]
history_window.destroy()
relay.set('Travel')
with patch.object(sp,'Popen') as launch:
 for enabled in (True,False):
  proc=None
  relay_session.set(enabled)
  start()
  benchmark='--relay-test' in sys.argv
  assert launch.call_args.kwargs['env']['LINKFUSION_SESSION_BENCH']==str(int(enabled or benchmark))
  assert launch.call_args.kwargs['env']['LINKFUSION_SPEED_TEST']==('Relay' if benchmark else 'Cloudflare')
  assert launch.call_args.kwargs['env']['LINKFUSION_RELAY']=='travel'
  assert proc.direct==enabled and proc.auto_select!=enabled
  proc.routed=False
  scratch=pathlib.Path(proc.key_temp.name)
  (scratch/'mock-file').write_text('test')
  check_cleanup(proc)
  assert not scratch.exists()
root.destroy()
sandbox.cleanup()
assert not dashboard_errors, dashboard_errors
print('OK')
