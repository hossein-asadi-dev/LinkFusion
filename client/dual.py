import asyncio as a, sys, os, struct, secrets, socket, ipaddress, pathlib, subprocess, time
server=sys.platform!='win32'
usage=None
upstream_socket=None
direct_routes=None
stream_ingest=False
streams={}
BASIC_STREAM_LIMIT=64
FULL_STREAM_LIMIT=256
# Only the loopback benchmark can request a trailer on its upload reply.
benchmarks={}
class Benchmark:
 def __init__(self):
  self.prefix=b''
  self.longest=0.
 def record(self,data,wait):
  if len(self.prefix)<9:self.prefix+=data[:9-len(self.prefix)]
  self.longest=max(self.longest,wait)
 def trailer(self):
  if self.prefix[:1]!=b'U' or self.prefix[5:9]!=b'LFv1':return b''
  return b'LF'+min(0xffffffff,round(self.longest*1e6)).to_bytes(4,'big')

counter=0
lanes=[]
header=struct.Struct('!III')
# ACKs travel on the same SSH path, outside the ordered payload queue.
ACK=0xffffffff
paths=[]
allowed=None
read_size=32768
credit=a.Event()
class PathState:
 def __init__(self,w):
  self.w=w
  self.track_ack=getattr(w,'track_ack',None)
  self.rate=1500000.
  self.base=.2
  self.received=0
  self.flight=0
  self.sent={}
  self.last=None
  self.sample=0
  self.window=512*1024
 def reserve(self,seq,n,now):
  self.sent[seq]=(now,n)
  self.flight+=n
 def ack(self,seq):
  now=time.monotonic()
  start,n=self.sent.pop(seq)
  self.flight-=n
  if self.track_ack:self.track_ack(n-header.size,now-start)
  self.delivered(now,now-start,n)
  credit.set()
 def delivered(self,now,delay,n):
  self.base=min(self.base,delay)
  if self.last is None:
   self.last=now
  self.sample+=n
  elapsed=now-self.last
  if elapsed>=.12:
   if self.sample>=65536:
    measured=self.sample/elapsed
    self.rate=.6*self.rate+.4*measured
    self.window=max(196608,min(4194304,self.rate*(self.base+.16)))
   self.last=now
   self.sample=0
  if not self.flight:
   self.last=None
   self.sample=0
 def cost(self,n):
  return self.base/2+(self.flight+n)/self.rate

async def send(i,data):
 global counter
 n=len(data)+12
 while True:
  pool=allowed() if allowed else paths
  available=[p for p in pool if p.flight+n<=p.window]
  if available: break
  credit.clear()
  await a.wait_for(credit.wait(),30)
 p=min(available,key=lambda x:x.cost(n))
 counter=(counter+1)%4294967296
 p.reserve(counter,n,time.monotonic())
 if usage:usage.check(any_blocked=True)
 p.w.write(header.pack(counter,i,len(data))+data)
 if usage:usage.record(p.index,up=n)
 await p.w.drain()

async def relay(i,r,w):
 try:
  while data:=await r.read(read_size):
   await send(i,data)
  if i in benchmarks:
   trailer=benchmarks[i].trailer()
   if trailer:await send(i,trailer)
 except Exception: pass
 finally:
  benchmarks.pop(i,None)
  streams.pop(i,None)
  w.close()
  await send(i,b'')

extended=False
def enable_full():
 global extended,ft,excluded
 import full_transport as ft
 excluded=ft.local_addresses() | {os.getenv('LINKFUSION_SERVER')}
 extended=True

if server and os.getenv('LINKFUSION_FULL')=='1':enable_full()

async def datagrams(i):
 stream=streams[i]=ft.DatagramStream()
 try:
  await send(i,b'OK')
  upstream=None
  if upstream_socket is not None:
   upstream=lambda:via_upstream(upstream_socket,ft.UOT,0)
  await stream.serve(lambda packet:send(i,packet),excluded,upstream,direct_routes)
 except (OSError,ValueError,a.IncompleteReadError,TimeoutError):pass
 finally:
  streams.pop(i,None)
  await send(i,b'')

def permitted_destination(ip):
 # Check the resolved numeric address, then dial that same address without a second lookup.
 address=ipaddress.IPv4Address(ip)
 ssh=os.getenv('SSH_CONNECTION','').split()
 local=ssh[2] if len(ssh)==4 else None
 return address.is_global and not address.is_multicast and str(address) not in (os.getenv('LINKFUSION_SERVER'),local)

async def via_upstream(path,host,port):
 r,w=await a.open_unix_connection(path)
 try:
  w.write(f'CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n'.encode('ascii'))
  await w.drain()
  reply=await r.readuntil(b'\r\n\r\n')
  if reply.split(b'\r\n',1)[0].split()[:2]!=[b'HTTP/1.1',b'200']:
   raise ConnectionError('Upstream refused CONNECT')
  return r,w
 except BaseException:
  w.close()
  raise

async def chain_target(host,port,literal):
 if direct_routes is not None:
  direct_routes.refresh()
  if literal is not None:
   if direct_routes(literal):return str(literal)
  elif direct_routes.starts:
   try:
    answers=await a.wait_for(a.get_running_loop().getaddrinfo(
     host,port,family=socket.AF_INET,type=socket.SOCK_STREAM),2)
   except (OSError,a.TimeoutError):
    return None
   direct_routes.refresh()
   for answer in answers:
    ip=answer[4][0]
    if permitted_destination(ip) and direct_routes(ipaddress.IPv4Address(ip)):
     return ip
 return None

async def connect(i,host,port):
 try:
  bench=os.getenv('LINKFUSION_BENCH')=='1' and host=='127.0.0.1' and port==19841
  if upstream_socket is not None:
   if extended:
    if len(streams)>=FULL_STREAM_LIMIT:raise ValueError()
    if host==ft.UOT:return await datagrams(i)
   if bench or not 1<=port<=65535 or (not extended and port not in (80,443)):raise ValueError()
   # Pin direct connections to a checked IP. Other names resolve at the exit.
   try:literal=ipaddress.ip_address(host)
   except ValueError:
    literal=None
    if not host.isascii() or len(host)>=254 or not host.replace('.','').replace('-','').isalnum():raise ValueError()
   if literal is not None:
    if extended:
     if '%' in host or not ft.public(host,excluded):raise ValueError()
    elif literal.version!=4 or not permitted_destination(host):raise ValueError()
   if stream_ingest and host=='stream.linkfusion.invalid' and port==443:
    r,w=await a.wait_for(a.open_connection('127.0.0.1',19440),3)
   elif (target:=await chain_target(host,port,literal)) is not None:
    if extended and not ft.public(target,excluded):raise ValueError()
    r,w=await a.wait_for(a.open_connection(target,port),12)
   else:
    r,w=await a.wait_for(via_upstream(upstream_socket,host,port),15)
  elif extended and not bench:
   if len(streams)>=FULL_STREAM_LIMIT:raise ValueError()
   if host==ft.UOT:return await datagrams(i)
   ip,port=await ft.destination(host,port,socket.SOCK_STREAM,excluded)
  else:
   if not bench and port not in (80,443): raise ValueError()
   results=await a.get_running_loop().getaddrinfo(host,port,family=socket.AF_INET,type=socket.SOCK_STREAM)
   ip=results[0][4][0]
   if not bench and not permitted_destination(ip): raise ValueError()
  if upstream_socket is None:
   r,w=await a.wait_for(a.open_connection(ip,port),12)
 except Exception:
  await send(i,b'')
  return
 streams[i]=w
 if bench:benchmarks[i]=Benchmark()
 await send(i,b'OK')
 await relay(i,r,w)

async def client(r,w):
 import full_transport as ft
 i=secrets.randbelow(2**31-1)
 while i in streams:i=secrets.randbelow(2**31-1)
 socks=False
 try:
  first=await a.wait_for(r.readexactly(1),10)
  full='--full' in sys.argv
  socks=first==b'\x05' and full
  if socks:
   dest=await a.wait_for(ft.socks_connect(r,w),10)
  else:
   req=first+await a.wait_for(r.readuntil(b'\r\n\r\n'),10)
   method,dest,_=req.split(b'\r\n')[0].split()
   if method!=b'CONNECT':raise ValueError()
  # Full Tunnel multiplexes Windows SOCKS traffic and hotspot HTTP CONNECT
  # over the same session. Apply one budget regardless of the frontend.
  if not lanes: raise ValueError()
  if len(streams)>=(FULL_STREAM_LIMIT if full else BASIC_STREAM_LIMIT):
   w.write(ft.ERROR if socks else b'HTTP/1.1 503 Service Unavailable\r\nRetry-After: 1\r\nConnection: close\r\n\r\n')
   w.close()
   return
  f=streams[i]=a.get_running_loop().create_future()
  await send(i+2**31,dest)
  if await a.wait_for(f,18)!=b'OK': raise ValueError()
  streams[i]=w
  w.write(ft.OK if socks else b'HTTP/1.1 200 Connection established\r\n\r\n')
  await relay(i,r,w)
 except Exception:
  streams.pop(i,None)
  w.write(ft.ERROR if socks else b'HTTP/1.1 502 Bad Gateway\r\n\r\n')
  w.close()

async def receive(r,q,p):
 while True:
  seq,i,n=header.unpack(await r.readexactly(12))
  if usage:usage.record(p.index,down=12)
  if i==ACK and n==0:
   p.ack(seq)
   continue
  data=await r.readexactly(n)
  if usage:usage.record(p.index,down=n,up=12)
  p.received+=n
  await q.put((seq,i,data))
  p.w.write(header.pack(seq,ACK,0))
  await p.w.drain()

async def dispatch(q):
 pending={}
 nextseq=1
 while True:
  seq,i,data=await q.get()
  # Measure only time waiting for a sequence gap, excluding socket drain.
  now=time.monotonic() if benchmarks else 0.
  pending[seq]=(i,data,now)
  if len(pending)>2048: raise ValueError()
  while nextseq in pending:
   i,data,queued=pending.pop(nextseq)
   nextseq=(nextseq+1)%4294967296
   w=streams.get(i)
   if isinstance(w,a.Future):
    if not w.done(): w.set_result(data)
    await a.sleep(0)
    while streams.get(i) is w: await a.sleep(.001)
   elif w:
    if data:
     if i in benchmarks:benchmarks[i].record(data,now-queued if queued else 0.)
     try:
      w.write(data)
      await a.wait_for(w.drain(),15)
     except Exception: w.close()
    else: w.close()
   elif server and data and i>=2**31:
    i-=2**31
    try:
     host,port=data.decode('ascii').rsplit(':',1)
     if extended and ':' in host:host=str(ipaddress.IPv6Address(host.removeprefix('[').removesuffix(']')))
     elif len(host)>=254 or not host.replace('.','').replace('-','').isalnum():raise ValueError()
     if i not in streams:a.create_task(connect(i,host,int(port)))
    except Exception: pass

async def monitor():
 last=time.monotonic()
 while True:
  await a.sleep(1)
  now=time.monotonic()
  rates=[p.received*8e-6/(now-last) for p in paths]
  for p in paths: p.received=0
  last=now
  print(' '.join(f'{v:.2f}' for v in rates),flush=True)

async def run():
 global usage
 loop=a.get_running_loop()
 readers=[]
 processes=[]
 q=a.Queue(128)
 if server:
  path=sys.argv[1]
  r=a.StreamReader()
  await loop.connect_read_pipe(lambda:a.StreamReaderProtocol(r),sys.stdin.buffer)
  t,p=await loop.connect_write_pipe(a.streams.FlowControlMixin,sys.stdout.buffer)
  readers.append(r)
  lanes.append(a.StreamWriter(t,p,None,loop))
  for index in range(1,int(sys.argv[2])):
   path=sys.argv[1]+'-'+str(index)
   fut=loop.create_future()
   def accept(r,w): fut.set_result((r,w))
   s=await a.start_unix_server(accept,path)
   try:
    lanes[0].write(b'R')
    r,w=await a.wait_for(fut,20)
    readers.append(r)
    lanes.append(w)
   finally:
    s.close()
    if os.path.exists(path): os.unlink(path)
  lanes[0].write(b'Y')
 else:
  ips=sys.argv[1:]
  if not ips: raise ValueError()
  for ip in ips: ipaddress.IPv4Address(ip)
  import network_tasks
  from usage import Usage
  devices=network_tasks.interfaces()
  usage=Usage([devices[ip][1] for ip in ips],'SSH')
  usage.check(any_blocked=True)
  path='/run/user/$(id -u)/dual-'+secrets.token_hex(12)
  import config_keys, relay_profiles
  settings=relay_profiles.connection(os.environ['LINKFUSION_RELAY'],'SSH')
  target=settings['user']+'@'+settings['server']
  with config_keys.temporary_keys(settings,config_keys.SSH) as directory:
   ssh=relay_profiles.ssh_args(settings,directory)
   for j,ip in enumerate(ips):
    if j and await a.wait_for(readers[0].readexactly(1),25)!=b'R': raise ConnectionError()
    cmd=('nc -U '+path+'-'+str(j) if j else 'nice -n 10 python3 ~/.local/lib/linkfusion-dual-v2.py '+path+' '+str(len(ips)))
    proc=await a.create_subprocess_exec(*ssh,'-oCompression=no','-oServerAliveInterval=10','-oServerAliveCountMax=2','-oConnectTimeout=8','-b',ip,target,cmd,stdin=-1,stdout=-1,creationflags=subprocess.CREATE_NO_WINDOW)
    processes.append(proc)
    readers.append(proc.stdout)
    lanes.append(proc.stdin)
   if await a.wait_for(readers[0].readexactly(1),25)!=b'Y': raise ConnectionError()
  listener=await a.start_server(client,'127.0.0.1',18765)
  print('ready',ips,flush=True)
 try:
  paths.extend(PathState(w) for w in lanes)
  tasks=[]
  if not server:
   for j,p in enumerate(paths):p.index=j
   async def supervise():
    import threading
    stopped=threading.Event()
    if os.getenv('LINKFUSION_USAGE_SESSION'):
     def watch():
      os.read(sys.stdin.fileno(),1)
      stopped.set()
     threading.Thread(target=watch,daemon=True).start()
    while not stopped.is_set():
     usage.check(any_blocked=True)
     await a.sleep(.1)
    raise a.CancelledError
   tasks.extend([monitor(),supervise()])
  await a.gather(dispatch(q),*tasks,*(receive(r,q,p) for r,p in zip(readers,paths)))
 finally:
  for w in lanes: w.close()
  for proc in processes:
   if proc.returncode is None: proc.kill()
if __name__=='__main__':
 try: a.run(run())
 except (a.IncompleteReadError,a.CancelledError): pass
 except Exception as exc:
  if not server:print('failed '+str(exc)[:110],flush=True)
  raise
 finally:
  if usage:usage.close()
