import network_tasks, lifetime, relay_profiles, config_keys
import os,subprocess as sp,socket as s,threading,struct,time,sys,json,pathlib,atexit,base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
P=pathlib.Path
base=P(os.environ['LOCALAPPDATA'])/'LinkFusionRuntime'
box=base/'sing'/'sing-box-1.14.12-windows-amd64'/'sing-box.exe'
full='--tun' in sys.argv
protect='--protect' in sys.argv
revision=0
confirmed=None
links=[x for x in sys.argv[1:] if not x.startswith('--')]
hidden=dict(creationflags=sp.CREATE_NO_WINDOW)
profile=os.environ['LINKFUSION_RELAY']
settings=relay_profiles.connection(profile,'MPTCP')
relay=relay_profiles.root()/'logs'
relay.mkdir(parents=True,exist_ok=True)
port=int(os.getenv('LINKFUSION_PROXY_PORT','18765'))
offset=100 if port!=18765 else 0
if full and offset:raise ValueError('Windows routing requires port 18765')
log=open(relay/(profile+'.log'),'w',buffering=1)
sys.stderr=log
def run(args,**kw):
 return sp.Popen(args,stdin=-1,stdout=-1,stderr=log,**hidden,**kw)
def quitproc(p):
 if p.poll() is None:
  if p.stdin.closed or getattr(p,'job',None):p.kill();p.wait();return
  try:p.stdin.close();p.wait(timeout=2)
  except Exception:p.kill()
def start():
 global tx,rx,ip,vm,counts,client,up,rtts,usage
 if not 1<=len(links)<=8:raise ValueError('Linux MPTCP limit: 8 adapters')
 counts=[0]*len(links);up=[0]*len(links);rtts=[collections.deque(maxlen=13) for _ in links]
 runtime=P(os.environ['LOCALAPPDATA'])/'LinkFusion/runtime'
 native=runtime/'qemu/qemu-system-x86_64.exe'
 backend=os.getenv('LINKFUSION_VM','auto')
 if backend not in ('auto','wsl','native'):raise ValueError('Unknown LinkFusion VM backend')
 use_native=backend=='native' or (backend=='auto' and all(f.is_file() for f in (native,runtime/'vmlinuz-virt',runtime/'linkfusion.img')))
 if use_native:
  # Windows software emulation uses the same kernel and guest, with loopback-only sockets.
  ip='127.0.0.1'
  emulator=[str(native),'-accel','tcg','-L',str(native.parent/'share')]
  kernel,initrd=str(runtime/'vmlinuz-virt'),str(runtime/'linkfusion.img')
 else:
  wsl=['wsl.exe','-d','LinkFusionLab','--exec']
  release=sp.check_output(wsl+['/bin/uname','-r'],**hidden).decode().lower()
  if 'microsoft' in release and 'wsl2' not in release and 'microsoft-standard' not in release:
   ip='127.0.0.1'  # WSL 1 shares the Windows network stack.
  else:
   ip=sp.check_output(wsl+['/sbin/ip','-4','addr','show','eth0'],**hidden).decode().split('inet ')[1].split('/')[0]
  emulator=['/usr/bin/qemu-system-x86_64']
  kernel,initrd='/boot/vmlinuz-virt','/root/linkfusion.img'
 print('VM backend:', 'Windows QEMU' if use_native else 'WSL', file=log)
 lifetime.reserve_proxy(port)
 devices.update(network_tasks.interfaces())
 from usage import Usage
 usage=Usage([devices[ip][1] for ip in links],'MPTCP')
 atexit.register(usage.close)
 usage.check(any_blocked=True)
 cmd=emulator+['-nodefaults','-display','none','-serial','stdio','-m','620','-no-reboot','-kernel',kernel,'-initrd',initrd,'-append',f'console=ttyS0 quiet panic=1 lfcount={len(links)}']
 for j in range(1,len(links)+1):
  cmd+=['-netdev',f'socket,id=n{j},listen={ip}:{19820+offset+j}','-device',f'virtio-net-pci,netdev=n{j},mac=52:54:00:ab:cd:{j:02x},romfile=']
 cmd+=['-netdev',f'user,id=app,restrict=on,hostfwd=tcp:{ip}:{19839+offset}-10.0.2.15:8999','-device','virtio-net-pci,netdev=app,romfile=']
 # Wait for the previous guest to release its ports before creating a session.
 for attempt in range(3):
  vm=run(cmd if use_native else wsl+['/usr/bin/python3','-c',lifetime.SUPERVISOR]+cmd)
  atexit.register(quitproc,vm)
  if use_native:vm.job=lifetime.own_proxy(vm)
  for line in vm.stdout:
   print(line.decode(errors='replace').strip(),file=log)
   if b'GUEST READY' in line:break
  else:
   if attempt==2:raise RuntimeError('Guest failed to start. Check the LinkFusion logs folder.')
   time.sleep(1)
   continue
  break
 key,pw=credentials()
 atexit.register(goodbye)
 tx,rx=AESGCM(key[:32]),AESGCM(key[32:])
 workers=[threading.Thread(target=lane,args=(j,local),daemon=True) for j,local in enumerate(links,1)]
 for t in workers:t.start()
 threading.Thread(target=heartbeats,daemon=True).start()
 def trace():
  for line in vm.stdout:print(line.decode().strip(),file=log)
 threading.Thread(target=trace,daemon=True).start()
 out=dict(type='shadowsocks',server=ip,server_port=19839+offset,method='aes-256-gcm',password=pw,udp_over_tcp=True)
 cfg={'log':{'level':'warn'},'inbounds':[dict(type='mixed',listen='127.0.0.1',listen_port=port)],'outbounds':[out]}
 client=run([str(box),'run','-c','stdin'])
 atexit.register(quitproc,client)
 client.job=lifetime.own_proxy(client)
 client.stdin.write(json.dumps(cfg).encode());client.stdin.close()
 for i in range(30):
  if client.poll()!=None:raise RuntimeError('local proxy failed')
  try:
   with s.create_connection(('127.0.0.1',port),.5) as conn:
    conn.sendall(bytes([5,1,0]))
    if conn.recv(2)==bytes([5,0]) and latest:break
    time.sleep(.2)
  except OSError:time.sleep(.4)
 else:raise RuntimeError('probe failed')
 stop=threading.Event()
 route=None
 if full:
  import windows_routing
  route=windows_routing.Routing('--full' in sys.argv,'--kill-switch' in sys.argv)
  atexit.register(route.close)
 if '--control' in sys.argv:
  def watch():
   global protect,revision,confirmed
   while True:
    cmd=sys.stdin.buffer.read(1)
    if cmd in (b'H',b'J'):
     if route:route.share_command(cmd,sys.stdin.buffer.read)
     continue
    if cmd in (b'Y',b'N'):
     selector.set_adaptive(cmd==b'Y')
     continue
    if cmd==b'T' and not protect:
     selector.start()
     continue
    selector.finish(commit=cmd==b'Z')
    if cmd in (b'X',b'Z'):continue
    if cmd not in (b'B',b'R'):break
    confirmed=None
    protect=cmd==b'R'
    revision+=1
   if route:route.close(manual=cmd==b'!')
   stop.set()
  threading.Thread(target=watch,daemon=True).start()
 if route:
  route.start(server[0],'mptcp')
  if route.stopped.is_set():return
  def failed(reason):
   print('failed '+reason,flush=True)
   stop.set()
  threading.Thread(target=route.monitor,args=(failed,),daemon=True).start()
 print('ready',flush=True)
 prev=time.monotonic()
 while not stop.is_set() and all(t.is_alive() for t in workers) and all(p.poll() is None for p in (vm,client)):
  time.sleep(1);now=time.monotonic()
  usage.check()
  if now-max(latest.values(),default=0)>45:break
  import statistics
  rates=lambda a:[round(x*8e-6/(now-prev),3) for x in a]
  live=[j in sockets and not usage.blocked(j-1) and now-latest.get(j,0)<.32 for j in range(1,len(links)+1)]
  alive={j for j,ok in enumerate(live,1) if ok}
  down_rates,up_rates=rates(counts),rates(up)
  if not protect:selector.observe(now,rates(payload_down),rates(payload_up),alive,set(quality.routes))
  payload_down[:]=[0]*len(links)
  payload_up[:]=[0]*len(links)
  states=selector.telemetry(alive,alive-set(policy),protect)
  print(json.dumps(dict(**states,protected=confirmed,total=rates(totals),down=down_rates,up=up_rates,ping=[round(statistics.median(q.copy())) if q and now-latest.get(j,0)<1.5 else None for j,q in enumerate(rtts,1)])),flush=True)
  totals[:]=[0,0]
  up[:]=[0]*len(links)
  prev=now;counts[:]=[0]*len(links)
import itertools,collections
server=(settings['server'],settings['mptcp_port'])
devices={}
def bind_link(sock,local):
 index,name=devices[local]
 # Winsock IP_UNICAST_IF takes the interface index in network byte order.
 sock.setsockopt(s.IPPROTO_IP,getattr(s,'IP_UNICAST_IF',31),struct.pack('!I',index))
 sock.bind((local,0))

def credentials():
 ctx=config_keys.tls_context(settings)
 ctx.set_alpn_protocols(['linkfusion-links/1'])
 for addr in links:
  if addr not in devices:continue
  try:
   with s.socket(s.AF_INET,s.SOCK_STREAM) as raw:
    raw.settimeout(4);bind_link(raw,addr);raw.connect(server)
    with ctx.wrap_socket(raw,server_hostname=config_keys.server_name(settings)) as tls:
     request=b'R' if protect else b'B'
     if tls.selected_alpn_protocol()=='linkfusion-links/1':
      request+=bytes([len(links)])
     tls.sendall(request)
     data=tls.makefile('rb').read(108)
     relay_profiles.check_link_reply(data)
     if len(data)==108:return data[:64],data[64:].decode()
  except OSError as e:print(e,file=log)
 raise ConnectionError('No authenticated control path')
sockets={}
gates={}
locks={}
seqs=collections.defaultdict(lambda:itertools.count(1))
seen=set()
top=0
guard=threading.Lock()
from link_quality import Quality,ack_only,upload_routes
quality=Quality()
from selection import Selector
def send_choice(message):
 for j in list(sockets):
  transmit(j,message,True)
selector=Selector(len(links),port,send_choice)
policy={}
latest={}
blocked=set()
totals=[0,0]
# Pure TCP acknowledgements from a busy download should not drive upload
# route trials, or vice versa. Keep the original wire counters for the UI.
payload_down=[0]*len(links)
payload_up=[0]*len(links)
def transmit(j,b,probe=False):
 nonce=struct.pack('!IQ',j,next(seqs[j]))
 msg=nonce+tx.encrypt(nonce,b,None)
 path=j
 probe_state=selector.testing
 test=selector.up if probe_state and probe_state[0] else ()
 payload=not probe and not ack_only(b)
 if payload and not protect and (test or j in policy):
  path=(j if j in test else test[0]) if test else policy.get(j,j)
 if not probe and (usage.blocked(path-1) or (not test and time.monotonic()-latest.get(path,0)>.32)):
  path=next((k for k in list(sockets) if not usage.blocked(k-1) and time.monotonic()-latest.get(k,0)<.24),j)
 if not probe:totals[1]+=len(b)
 for dest in (list(sockets) if protect and not probe else [path]):
  if dest in blocked or usage.blocked(dest-1):continue
  try:
   sockets[dest].send(msg)
   usage.record(dest-1,up=len(msg)+28)
   if not probe:up[dest-1]+=len(msg)
   if payload:payload_up[dest-1]+=len(b)
  except (OSError,KeyError):pass
def goodbye():
 for j in list(sockets):transmit(j,b'bye',True)
def channel(j,local):
 global top,seen,confirmed
 failures=0
 while True:
  try:
   with s.socket(2,2) as u:
    if failures or local not in devices:
     found=network_tasks.interfaces()
     if local not in found:raise OSError('Address missing. Refresh and Apply.')
     devices[local]=found[local]
    bind_link(u,local);u.connect(server)
    u.settimeout(.5)
    opened=time.monotonic()
    print('Link',j,devices[local],local,u.getsockname()[1],file=log)
    u.setsockopt(s.SOL_SOCKET,s.SO_RCVBUF,2097152)
    sockets[j]=u
    while True:
     try:data=u.recv(1800)
     except s.timeout:
      if usage.blocked(j-1):
       opened=time.monotonic()
       continue
      if time.monotonic()-max(opened,latest.get(j,0))>3:
       raise TimeoutError('No UDP reply. Reopening path.')
      continue
     usage.record(j-1,down=len(data)+28)
     if usage.blocked(j-1) or j in blocked or len(data)<29:continue
     try:b=rx.decrypt(data[:12],data[12:],None)
     except Exception:continue
     failures=0
     if b.startswith(b'pick'):
      selector.confirm(b);continue
     if b.startswith(b'ping'):
      latest[j]=time.monotonic()
      quality.echo(j,struct.unpack("!d",b[4:12])[0],latest[j])
      rtts[j-1].append((latest[j]-struct.unpack('!d',b[4:12])[0])*1000)
      rev,state=struct.unpack('!Qc',b[12:])
      if rev==revision:confirmed=state==b'R'
      continue
     counts[j-1]+=len(data)
     k,num=struct.unpack('!IQ',data[:12])
     with guard:
      if num in seen or num<=top-8192:continue
      top=max(top,num);seen.add(num)
      if len(seen)>16384:seen={v for v in seen if v>top-8192}
     totals[0]+=len(b)
     if not ack_only(b):payload_down[j-1]+=len(b)
     latest[j]=time.monotonic()
     if b.startswith(b'ping'):continue

     if k not in gates:continue
     eth=bytes.fromhex(f'525400abcd{k:02x}0200000000010800')
     with locks[k]:gates[k].sendall(struct.pack('!I',len(b)+14)+eth+b)
  except (OSError,sp.SubprocessError,ValueError) as exc:
   sockets.pop(j,None)
   failures+=1
   print('Link',j,local,'retry',failures,str(exc),file=log)
   time.sleep(min(4,.25*failures))
def heartbeats():
 global policy
 while True:
  now=time.monotonic()
  live={k for k in list(sockets) if not usage.blocked(k-1) and now-latest.get(k,0)<.32}
  quality.update(now,live)
  chosen=selector.up
  rates=selector.samples[0]
  policy=upload_routes({j:rates.get(j) or 1 for j in live},live,quality.routes,chosen) if chosen else quality.routes
  for j in list(sockets):
   stamp=time.monotonic()
   quality.sent(j,stamp)
   transmit(j,b'ping'+struct.pack('!dQc',stamp,revision,b'R' if protect else b'B'),True)
  time.sleep(.045 if any(v>0 for v in counts) else .11)
def lane(j,local):
 c=s.socket()
 for i in range(90):
  try:c.connect((ip,19820+offset+j));break
  except OSError:time.sleep(.4)
 else:return
 c.setsockopt(6,1,1)
 locks[j]=threading.Lock();gates[j]=c
 threading.Thread(target=channel,args=(j,local),daemon=True).start()
 try:
  with c.makefile('rb') as f:
   while True:
    n=f.read(4)
    if len(n)!=4:return
    size=int.from_bytes(n,'big')
    b=f.read(size)
    if len(b)!=size:return
    if b[12:14]==b'\x08\x00':transmit(j,b[14:])
 except ConnectionResetError:
  # Windows QEMU resets the lane sockets when its job is closed.
  if vm.poll() is None:print('Guest closed lane',j,file=log)
 finally:
  gates.pop(j,None)
  c.close()

if __name__=="__main__":
 try:start()
 except Exception as exc:
  print('failed '+str(exc).splitlines()[0][:85],flush=True)
  raise
