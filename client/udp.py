import asyncio as a, sys, os, socket, secrets, struct, time
from pathlib import Path
import dual as m
server=m.server
linux_client=not server and sys.platform=='linux'
meter=None
usage=None
if server:
 udp_port=int(os.getenv('LINKFUSION_UDP_PORT','42002'))
else:
 import config_keys, relay_profiles
 if linux_client:
  settings=relay_profiles.decode_config(relay_profiles.read_object(Path(os.environ['LINKFUSION_UPSTREAM_PROFILE'])))
  if 'UDP' not in relay_profiles.modes(settings):raise ValueError('Upstream requires UDP credentials')
 else:
  profile=os.environ['LINKFUSION_RELAY']
  settings=relay_profiles.connection(profile,'UDP')
 address,udp_port=settings['server'],settings['udp_port']
controlled=not server and '--control' in sys.argv
selected=()
pick_rev=0
selector=None
if controlled:
 from link_quality import Quality
 quality=Quality()
# Only peers that exchanged this ordered KCP message understand the extra
# authenticated datagrams. Old relays ignore unknown application messages.
FAILOVER=b'LF-path-v1'
PROBE_INTERVAL=.055
STALE=.20
MAX_SILENCE=.35
ONE_WAY=.65
WINDOW=384

# A KCP datagram may bundle several little-endian segments. Keep only PUSH
# segments still awaiting acknowledgement. KCP itself remains responsible
# for ordered delivery, retransmission timers and duplicate suppression.
KCP_HEADER=struct.Struct('<IBBHIIII')
PUSH,ACK=81,82

class RetryWindow:
 def __init__(self):
  self.pending={}
  self.pushes=0
  self.retransmits=0
  self.rounds=0
  self.next_retry=0
  self.queue=[]

 def observe(self,packet,outbound):
  offset=0
  while offset+KCP_HEADER.size<=len(packet):
   _,cmd,_,_,_,seq,una,length=KCP_HEADER.unpack_from(packet,offset)
   end=offset+KCP_HEADER.size+length
   if end>len(packet):return
   if outbound:
    if cmd==PUSH:
     self.pushes+=1
     if seq in self.pending:self.retransmits+=1
     if seq not in self.pending and len(self.pending)>=WINDOW:
      del self.pending[next(iter(self.pending))]
     self.pending[seq]=packet[offset:end]
   else:
    if cmd==ACK:self.pending.pop(seq,None)
    # UNA cumulatively acknowledges earlier sequence numbers, including wrap.
    while self.pending:
     first=next(iter(self.pending))
     distance=(una-first)&0xffffffff
     if not 0 < distance < 0x80000000:break
     del self.pending[first]
   offset=end

 def reset(self):
  self.queue.clear()
  self.rounds=0
  self.next_retry=0

 def retry(self,now,send):
  if not self.pending:return
  if not self.queue:
   if self.rounds>=2 or now<self.next_retry:return
   self.queue=list(reversed(self.pending))
   self.rounds+=1
  # Pace repairs rather than dumping a full window onto the surviving NIC.
  for _ in range(6):
   if not self.queue:break
   packet=self.pending.get(self.queue.pop())
   if packet:send(packet)
  if not self.queue:self.next_retry=now+.28*self.rounds

if not server and not linux_client:sys.path.insert(0,str(Path(os.environ['LOCALAPPDATA'])/'LinkFusionRuntime'/'deps'))
from kcp import KCP
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
class Lane:
 def __init__(self,j):
  self.j=j
  self.r=a.StreamReader()
  self.k=KCP(j+1,max_transmission=1150,update_interval=10,resend_count=2,no_congestion_control=True,send_window_size=WINDOW,receive_window_size=768)
  self.k.include_outbound_handler(self.output)
  self.addr=None if server else (address,udp_port)
  self.last=time.monotonic()
  self.ready=a.Event()
  self.capable=False
  self.echo=None
  self.probe_stamp=None
  self.rtt=None
  self.jitter=0.
  self.silence=STALE
  self.switches=0
  self.switched_at=None
  self.switch_seconds=0.
  self.switch_reason=''
  self.recovered=0
  self.redirected=0
  self.retry=RetryWindow()
  self.wire_bytes=0
  self.ping=None
  self.sent=0
  self.payload=[0,0]
  self.upload_hint=None
  self.ack_count=0
  self.ack_time=0.
  self.ack_bytes=0
  self.drop_until=0
  self.seq=0
  self.top=-1
  self.seen=set()
 def track_ack(self,size,delay):
  self.ack_bytes+=size
  self.ack_count+=1
  self.ack_time+=delay
 def switch_stats(self,now):
  start=self.switched_at
  active=max(0.,now-start) if start is not None else 0.
  return self.switches,self.switch_seconds+active,self.switch_reason
 def stale_reason(self,now):
  if usage and usage.blocked(self.j):return "daily limit"
  if self.switched_at is not None:return self.switch_reason
  if self.echo is None:return 'inactive' if now-self.last>=12 else ''
  # Count from receipt. Incoming traffic buys a bounded grace period, but
  # only a direct probe reply confirms that both directions still work.
  if now-self.echo<self.silence:return ''
  if now-self.last>=self.silence:return 'silent'
  return 'no round trip' if now-self.echo>=ONE_WAY else ''

 def live(self,now):
  return not self.stale_reason(now)

 def echoed(self,stamp,now):
  sample=now-stamp
  if not 0<=sample<ONE_WAY or (self.probe_stamp is not None and stamp<=self.probe_stamp):return
  # Do not recover from a delayed reply sent before the switch.
  if self.switched_at is not None and stamp<self.switched_at:return
  was_live=self.live(now)
  self.probe_stamp=stamp
  self.echo=now
  self.ping=round(sample*1000)
  if self.rtt is None:self.rtt=sample
  self.jitter=.75*self.jitter+.25*abs(sample-self.rtt)
  self.rtt=.875*self.rtt+.125*sample
  self.silence=min(MAX_SILENCE,max(STALE,2*PROBE_INTERVAL+self.rtt+4*self.jitter))
  if self.switched_at is not None:
   self.switch_seconds+=now-self.switched_at
   self.switched_at=None
  if self.retry.rounds:self.retry.reset()
  if not was_live:m.credit.set()

 def redirect(self,carrier,packet,now):
  if self.switched_at is None:
   self.switches+=1
   self.switch_reason=self.stale_reason(now)
   self.switched_at=now
  self.redirected+=len(packet)
  carrier.transmit(b'R'+bytes([self.j])+packet)

 def alternate_path(self,now):
  if not self.capable or self.live(now):return None
  return max((p for p in paths if p.capable and p.live(now)),key=lambda p:p.echo or 0,default=None)

 def output(self,k,data):
  packet=bytes(data)
  if self.capable or (controlled and len(paths)==1):self.retry.observe(packet,True)
  now=time.monotonic()
  carrier=self.alternate_path(now)
  if carrier:self.redirect(carrier,packet,now)
  else:self.transmit(packet)

 def repair(self,now):
  carrier=self.alternate_path(now)
  if carrier:
   self.retry.retry(now,lambda packet:self.redirect(carrier,packet,now))

 def transmit(self,data):
  if usage and usage.blocked(self.j):return
  if not self.addr or (self.drop_until and time.monotonic()<self.drop_until):return
  self.seq+=1
  nonce=struct.pack('!IQ',self.j,self.seq)
  packet=nonce+tx.encrypt(nonce,data,None)
  try:
   if meter and not meter.charge(len(packet)+28,upload=False):return
   self.t.sendto(packet,self.addr)
   if usage:usage.record(self.j,up=len(packet)+28)
   self.wire_bytes+=len(packet)+28  # IPv4 + UDP
  except OSError:
   # A removed NIC must not take down the remaining datagram transports.
   if len(paths)==1:raise
 def incoming(self,data,addr,num):
  if self.drop_until and time.monotonic()<self.drop_until:return
  if num<=self.top-4096 or num in self.seen:return
  if self.addr and self.addr!=addr:
   if not (server and self.capable and num>self.top and data[:1]==b'?' and len(data)==9):return
  if meter and not meter.charge(len(data)+56,upload=True):return
  self.addr=addr
  self.top=max(self.top,num)
  self.seen.add(num)
  if len(self.seen)>8192:self.seen={x for x in self.seen if x>self.top-4096}
  now=time.monotonic()
  self.last=now
  if data[:1]==b"G":
   if game_session:game_session.incoming(data)
   return
  # Probe the physical socket outside ordered KCP. Relayed data cannot
  # falsely mark a failed link healthy, even during one-way loss.
  if self.capable:
   if len(data)==9 and data[:1]==b'?':
    self.transmit(b'!'+data[1:])
    return
   if len(data)==9 and data[:1]==b'!':
    stamp=struct.unpack('!d',data[1:])[0]
    if controlled:quality.echo(self.j+1,stamp,now)
    self.echoed(stamp,now)
    return
   if data==b'bye' and server:
    session_stop.set()
    return
   if len(data)>=26 and data[:1]==b'R':
    j=data[1]
    if j<len(paths) and paths[j].capable and j!=self.j and data[2]==j+1:
     self.recovered+=len(data)-2
     paths[j].receive_kcp(data[2:])
    return
  if len(data)>=24 and data[0]==self.j+1:self.receive_kcp(data)

 def receive_kcp(self,data):
  self.k.receive(data)
  if self.capable or (controlled and len(paths)==1):self.retry.observe(data,False)
  for buf in self.k.get_all_received():
   if buf.startswith(b'pick') and 12<=len(buf)<=12+len(paths):
    global selected,pick_rev
    if server:
     rev=struct.unpack('!Q',buf[4:12])[0]
     group=tuple(buf[12:])
     if any(not 1<=j<=len(paths) for j in group):continue
     if rev>pick_rev:
      selected=group;pick_rev=rev;m.credit.set()
     if rev==pick_rev and group==selected:self.k.enqueue(bytes(buf))
    elif selector:selector.confirm(buf)
   elif buf==FAILOVER:
    if server:self.k.enqueue(FAILOVER)
    self.capable=True
    self.echo=time.monotonic()
   elif buf.startswith(b'Q') and len(buf)==9:
    if server:self.k.enqueue(bytes(buf))
    else:self.ping=round((time.monotonic()-struct.unpack('!d',buf[1:])[0])*1000)
   elif buf==b'P':
    if server:self.k.enqueue(b'A')
    self.ready.set()
   elif buf==b'A':self.ready.set()
   elif buf[:1]==b'D':
    self.payload[0]+=len(buf)-1
    self.r.feed_data(buf[1:])
 def write(self,data):
  self.payload[1]+=len(data)
  self.sent+=len(data)
  self.k.enqueue(b'D'+data)
 async def drain(self):
  while self.k.get_outbound_packets()>850:await a.sleep(.01)
 def close(self):pass
class Receiver(a.DatagramProtocol):
 def datagram_received(self,b,addr):
  if len(b)<28:return
  j,num=struct.unpack('!IQ',b[:12])
  if j>=len(paths):return
  try:data=rx.decrypt(b[:12],b[12:],None)
  except InvalidTag:return
  paths[j].wire_bytes+=len(b)+28
  if usage:
   usage.record(j,down=len(b)+28)
   if usage.blocked(j):return
  paths[j].incoming(data,addr,num)
def access_enabled(identity):
 marker='restrict,command="/opt/linkfusion/start-restricted '+identity+'" '
 try:
  with open('/opt/linkfusion/.ssh/authorized_keys') as auth:
   return any(line.startswith(marker) for line in auth)
 except OSError:return False

async def tick():
 start=last=probe=time.monotonic()
 identity=os.getenv('LINKFUSION_KEY_ID') if server else None
 next_auth=0
 while True:
  now=time.monotonic()
  if usage:usage.check()
  if identity and now>=next_auth:
   if (meter and not meter.refresh()) or not access_enabled(identity):raise PermissionError('Access revoked')
   next_auth=now+1
  if all(now-p.last>45 for p in paths):raise TimeoutError('UDP inactive')
  for p in paths:
   if p.capable:
    p.repair(now)
    if now-probe>=PROBE_INTERVAL:
     if controlled:quality.sent(p.j+1,now)
     p.transmit(b'?'+struct.pack('!d',now))
   elif controlled and now-last>=1:p.k.enqueue(b'Q'+struct.pack('!d',now))
   elif not server and now-last>=8:p.k.enqueue(b'P')
   p.k.update(int((now-start)*1000))
  if now-probe>=PROBE_INTERVAL:
   probe=now
   m.credit.set()
  if now-last>=(1 if controlled else 8):last=now
  await a.sleep(.006)
def eligible():
 group=selected if server else selector.up if selector else ()
 now=time.monotonic()
 live=[p for p in m.paths if p.w.live(now)]
 pool=[p for p in live if p.w.j+1 in group] or live or m.paths
 weights=selector.retry_policy.weights if selector and selector.adaptive and not server else {}
 # Always give a surviving path full credit, including during a route change.
 if weights and not any(p in live and p.w.j+1 not in weights for p in pool):weights={}
 # Keep the outstanding ordered data small enough to replay on a single
 # surviving connection. Leave single-link sessions unchanged.
 if len(m.paths)>1:
  for p in m.paths:
   if not server:
    p.refresh(weights.get(p.w.j+1,100))
   elif p.w.capable:
    p.window=min(p.window,max(66000,min(196608,int(p.rate*.055))))
 return pool

async def report():
 import json
 def counters():
  return [(p.w.retry.pushes,p.w.retry.retransmits) for p in m.paths]
 previous=counters()
 prev=time.monotonic()
 while True:
  await a.sleep(1)
  now=time.monotonic()
  scale=8e-6/(now-prev);prev=now
  up=[round(p.w.sent*scale,3) for p in m.paths]
  down=[round(p.received*scale,3) for p in m.paths]
  live={p.w.j+1 for p in m.paths if p.w.live(now)}
  ping=[p.w.ping if p.w.j+1 in live else None for p in m.paths]
  for p in m.paths:p.received=0;p.w.sent=0
  quality.update(now,live)
  current=counters()
  retries=[(n-a,r-b) for (a,b),(n,r) in zip(previous,current)]
  previous=current
  selector.observe(now,down,up,live,set(quality.routes),retries)
  states=selector.telemetry(live,{p.w.j+1 for p in eligible()})
  print(json.dumps(dict(**states,total=[sum(down),sum(up)],down=down,up=up,ping=ping,udp=True,recovered=[p.w.recovered for p in m.paths])),flush=True)

async def run():
 global meter,usage
 if server:
  identity=os.getenv('LINKFUSION_KEY_ID')
  if identity and os.getenv('LINKFUSION_MANAGED')=='1':
   from relay_policy import Meter
   meter=Meter(identity,'UDP')
  n=int(sys.argv[1])
  key=bytes.fromhex(sys.stdin.readline().strip())
  if meter and not meter.claim(n):
   print('LIMIT',meter.max_links,flush=True)
   return
 else:
  if linux_client:
   ips=['0.0.0.0']
   devices=None
  else:
   import network_tasks
   ips=[ip for ip in sys.argv[1:] if ip not in ('--control','--tun','--full','--kill-switch','--shared-listener')]
   devices=network_tasks.interfaces()
   from usage import Usage
   usage=Usage([devices[ip][1] for ip in ips],'UDP')
   usage.check(any_blocked=True)
  n=len(ips)
  key=secrets.token_bytes(64)
  from contextlib import ExitStack
  with ExitStack() as auth:
   directory=auth.enter_context(config_keys.temporary_keys(settings,config_keys.SSH))
   ssh=relay_profiles.ssh_args(settings,directory)
   ssh.append('-oServerAliveInterval=15')
   if linux_client:
    ssh.append('-oConnectTimeout=10')
   else:
    helper=Path(__file__).with_name('relay_ssh.py').resolve().as_posix()
    ssh.extend(['-o',f'ProxyCommand="{Path(sys.executable).as_posix()}" -B "{helper}" {devices[ips[0]][0]} {ips[0]} %h %p'])
   command=relay_profiles.udp_command(settings,n,os.getenv('LINKFUSION_SESSION_BENCH')=='1')
   ssh.extend([settings['user']+'@'+address,command])
   proc=await a.create_subprocess_exec(*ssh,stdin=-1,stdout=-1,creationflags=0 if linux_client else 0x08000000)
   try:
    await session(n,key,proc,ips,devices,auth)
   finally:
    proc.stdin.close()
    try:await a.wait_for(proc.wait(),3)
    except a.TimeoutError:
     proc.kill()
     await proc.wait()
  return
 if '--relay-test' in sys.argv and os.getenv('LINKFUSION_ALLOW_TEST')=='1':
  import bench
  async with await a.start_server(bench.serve,'127.0.0.1',19841):
   os.environ['LINKFUSION_BENCH']='1'
   await session(n,key,None,None,None)
 else:await session(n,key,None,None,None)

async def session(n,key,proc,ips,devices,auth=None):
 global tx,rx,paths,selector,session_stop
 session_stop=a.Event()
 loop=a.get_running_loop()
 if not server:
  proc.stdin.write(key.hex().encode()+b'\n')
  reply=await a.wait_for(proc.stdout.readline(),15)
  relay_profiles.check_link_reply(reply)
  if reply!=b'OK\n':
   if os.getenv('LINKFUSION_SESSION_BENCH')=='1':
    raise RuntimeError('Relay test unavailable. Uncheck Relay test session for a normal connection.')
   raise RuntimeError('server unavailable')
  auth.close()
 tx,rx=AESGCM(key[:32]),AESGCM(key[32:])
 if server:tx,rx=rx,tx
 global game_session
 game_session=None
 paths=[Lane(j) for j in range(n)]
 for j,p in enumerate(paths):
  if server and j:p.t=paths[0].t;continue
  s=socket.socket(2,2)
  s.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,2097152)
  if not server and not linux_client:s.setsockopt(socket.IPPROTO_IP,31,struct.pack('!I',devices[ips[j]][0]))
  s.bind(('',udp_port) if server else (ips[j],0))
  p.t,_=await loop.create_datagram_endpoint(Receiver,sock=s)
  if not server:
   p.k.enqueue(b'P')
   if n>1:p.k.enqueue(FAILOVER)
 if sys.platform=='linux' and (os.getenv('LINKFUSION_GAME')=='1' or os.getenv('LINKFUSION_UPSTREAM_SOCKET') or getattr(m,'upstream_socket',None)):
  import game
  game_session=game.start(m,paths,server)
 if server:print('OK',flush=True)
 timer=a.create_task(tick())
 await a.wait_for(a.gather(*(p.ready.wait() for p in paths)),15)
 m.lanes.extend(paths)
 path_type=m.PathState
 if not server and n>1:
  from upload import UploadPath, CHUNK
  path_type=UploadPath
  m.read_size=CHUNK
 m.paths.extend(path_type(p) for p in paths)
 m.allowed=eligible
 q=a.Queue(128)
 route=None
 shared=None
 if controlled and '--shared-listener' in sys.argv:
  from reconnect import read_exact
  shared=socket.fromshare(read_exact(int.from_bytes(read_exact(2),'big')))
 elif not server and '--tun' in sys.argv:
  import windows_routing
  route=windows_routing.Routing('--full' in sys.argv,'--kill-switch' in sys.argv)
 if controlled:
  import threading
  manual=threading.Event()
  from selection import Selector
  def choose(data):
   for lane in paths:lane.k.enqueue(data)
  selector=Selector(n,int(os.getenv('LINKFUSION_PROXY_PORT','18765')),lambda data:loop.call_soon_threadsafe(choose,data),lanes=paths)
  if n>1:
   from upload import RateCache
   from relay_profiles import root
   selector.cache=RateCache(root()/'rates'/(profile+'.json'),address,[devices[ip][1] for ip in ips])
   selector.cache.seed(paths)
  from link_test import compare, TESTS
  import relay_upload, stability
  import json
  def emit(**fields):
   print('comparison '+json.dumps(fields),flush=True)
  def commands():
   while True:
    cmd=os.read(sys.stdin.fileno(),1)
    if cmd in (b'H',b'J'):
     if route:route.share_command(cmd,lambda n:os.read(sys.stdin.fileno(),n))
     continue
    if cmd in relay_upload.COMMANDS or cmd in (b'S',b'V'):
     if cmd in (b'S',b'V'):
      try:settings=stability.read_settings(lambda n:os.read(sys.stdin.fileno(),n))
      except ValueError as exc:
       emit(done=str(exc))
       continue
     if os.getenv('LINKFUSION_SESSION_BENCH')!='1':
      emit(done='Enable Relay test session before connecting.')
     elif selector.worker and selector.worker.is_alive():
      emit(done='Previous test is still stopping. Retry shortly.')
     elif cmd in (b'S',b'V'):
      selector.start(stability.run,selector,paths,emit,*settings,cmd==b'V')
     else:
      selector.start(relay_upload.compare,selector,paths,emit,*relay_upload.COMMANDS[cmd])
    elif cmd in TESTS:
     if selector.worker and selector.worker.is_alive():
      emit(done='Previous test is still stopping. Retry shortly.')
      continue
     index,seconds,mb,only=TESTS[cmd]
     selector.start(compare,selector,paths,index,seconds,emit,'--tun' in sys.argv,mb,only)
    elif cmd in (b'Y',b'N'):selector.set_adaptive(cmd==b'Y')
    elif cmd==b'T':selector.start()
    elif cmd in (b'X',b'Z'):selector.finish(commit=cmd==b'Z')
    else:
     if cmd==b'!':manual.set()
     selector.finish()
     try:loop.call_soon_threadsafe(main.cancel)
     except RuntimeError:
      if not loop.is_closed():raise
     return
  main=a.current_task()
  threading.Thread(target=commands,daemon=True).start()
 if not server:
  if linux_client:
   listener=await a.start_unix_server(m.client,os.environ['LINKFUSION_UPSTREAM_SOCKET'])
  elif shared:
   from reconnect import start_listener
   listener=start_listener(shared,m.client)
  else:
   listener=await a.start_server(m.client,'127.0.0.1',int(os.getenv('LINKFUSION_PROXY_PORT','18765')))
  async def announce():
   if route:
    try:
     await a.to_thread(route.start,address,'udp')
     print('ready',flush=True)
     def failed(reason):raise ConnectionError(reason)
     await a.to_thread(route.monitor,failed)
    finally:
     route.close(manual=controlled and manual.is_set())
   else:print('ready',flush=True)
 else:
  async def control():
   r=a.StreamReader()
   await loop.connect_read_pipe(lambda:a.StreamReaderProtocol(r),sys.stdin.buffer)
   await r.read()
   # SSH can disappear with the first NIC. Keep an authenticated live
   # UDP session until explicit close or loss of all its physical paths.
   while any(p.capable and time.monotonic()-p.last<5 for p in paths):
    try:
     await a.wait_for(session_stop.wait(),.25)
     break
    except a.TimeoutError:pass
   main.cancel()
  main=a.current_task()
  guard=a.create_task(control())
 tasks=[timer,m.dispatch(q),*(m.receive(p.r,q,state) for p,state in zip(paths,m.paths))]
 if linux_client:
  async def watch_ssh():
   await proc.wait()
   raise ConnectionError('Upstream SSH closed')
  tasks.extend([announce(),watch_ssh()])
 elif not server:tasks.extend([announce(),report() if controlled else m.monitor()])
 async def stop_on_bye():
  await session_stop.wait()
  main.cancel()
 if server:tasks.append(stop_on_bye())
 try:await a.gather(*tasks)
 finally:
  if controlled:selector.finish()
  if not server:
   for lane in paths:
    if lane.capable:
     for _ in range(3):lane.transmit(b'bye')
   listener.close()
  if game_session:game_session.close()
  for lane in paths:lane.t.close()
if __name__=='__main__':
 try:a.run(run())
 except a.CancelledError:pass
 except Exception as exc:
  if not server:print('failed '+(str(exc) or type(exc).__name__)[:110],flush=True)
  raise
 finally:
  if usage:usage.close()
  if meter:meter.close()
