import os,socket as s,sys,subprocess as sp,fcntl,struct,time,threading,select
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import json,base64,queue,atexit
import pwd
account=pwd.getpwnam(os.environ['LINKFUSION_USER'])
uid,gid=account.pw_uid,account.pw_gid
if not uid:raise ValueError('Use an unprivileged service account')
home=account.pw_dir
from ipaddress import IPv4Address
public_ip=str(IPv4Address(os.environ['LINKFUSION_SERVER']))
pw=base64.b64encode(os.urandom(32)).decode()
cfg={'log':{'disabled':True},'inbounds':[dict(type='shadowsocks',listen='127.0.0.1',listen_port=19840,network='tcp',method='aes-256-gcm',password=pw)],'outbounds':[dict(type='direct',tag='direct')],'route':{'rules':[{'ip_is_private':True,'action':'reject'},{'ip_cidr':[public_ip+'/32'],'action':'reject'}]}}
# Snapshot the host addresses before entering the private tunnel namespace.
if os.getenv('LINKFUSION_FULL')=='1':
 import ipaddress
 addresses=json.loads(sp.check_output(['ip','-j','address','show'],timeout=4))
 local={str(ipaddress.ip_address(a['local'])) for dev in addresses for a in dev['addr_info']}
 deny=[ip+('/128' if ':' in ip else '/32') for ip in sorted(local)]
 deny+=['::ffff:0:0/96','64:ff9b::/96','2002::/16','2001::/32','ff00::/8','224.0.0.0/4','240.0.0.0/4']
 cfg['route']['rules'].append(dict(ip_cidr=deny,action='reject'))
# Resolve names before matching private and relay IPs, including aliases.
cfg['dns']={'servers':[{'type':'local','tag':'local'}]}
cfg['route']['rules'].insert(0,dict(action='resolve',server='local',strategy='ipv4_only'))
if os.getenv('LINKFUSION_BENCH')=='1':
 cfg['route']['rules'].insert(0,dict(ip_cidr=['127.0.0.1/32'],port=19841,action='route',outbound='direct'))
box=sp.Popen([home+'/.local/linkfusion-mpt/sing-box','run','-c','stdin'],stdin=-1,stdout=sys.stderr,user=uid,group=gid,extra_groups=[],cwd=home+'/.local/linkfusion-mpt',env={'HOME':home,'PATH':'/usr/bin:/bin'})
box.stdin.write(json.dumps(cfg).encode());box.stdin.close()
atexit.register(box.terminate)
requests=queue.Queue(256)
def outbound():
 while True:
  c=requests.get()
  threading.Thread(target=feed,args=(c,),daemon=True).start()
pacer=threading.Lock()
next_send=0
def feed(c):
 global next_send
 try:
  with c,s.create_connection(('127.0.0.1',19840),4) as v:
   v.settimeout(30);c.settimeout(30)
   while True:
    ready=select.select([c,v],[],[],450)[0]
    if not ready:return
    for src in ready:
     protected=mode==b'R' and src is v
     data=src.recv(4096 if protected else 65536)
     if protected:
      with pacer:
       now=time.monotonic()
       target=max(now,next_send)
       next_send=target+len(data)/500000
      if target>now:time.sleep(target-now)
     if not data:return
     (v if src==c else c).sendall(data)
 except OSError:pass
threading.Thread(target=outbound,daemon=True).start()
import ssl,queue,collections,ipaddress
cert='/etc/linkfusion-mpt-link/'
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.minimum_version=ssl.TLSVersion.TLSv1_3
ctx.load_cert_chain(cert+'linkfusion-server.pem',cert+'linkfusion-server.key')
# Only the public trust bundle is readable after dropping privileges.
import re
managed=os.getenv('LINKFUSION_MANAGED')=='1'
if managed:
 import hashlib
 sys.path.insert(0,'/opt/linkfusion')
 from relay_policy import Meter
 ctx.set_alpn_protocols(['linkfusion-links/1'])
live_bundle=os.getenv('LINKFUSION_CLIENTS')
bundle=live_bundle or cert+'linkfusion-client.pem'
def client_pins():
 with open(bundle,encoding='ascii') as f:pem=f.read()
 blocks=re.findall(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----',pem,re.S)
 return pem,{ssl.PEM_cert_to_DER_cert(block) for block in blocks}
initial,pins=client_pins()
if pins:ctx.load_verify_locations(cadata=initial)
def allowed(peer):
 if not live_bundle:return peer in pins
 try:return peer in client_pins()[1]
 except (OSError,ValueError,ssl.SSLError):return False
ctx.verify_mode=ssl.CERT_REQUIRED
port=int(os.getenv('LINKFUSION_PORT','42001'))
ctrl=s.socket();ctrl.setsockopt(s.SOL_SOCKET,s.SO_REUSEADDR,1);ctrl.bind(('',port));ctrl.listen(12)
wake,notify=s.socketpair()
sessions=queue.Queue(2)
gate=threading.Event()
mode=b'B'
def welcome():
 gate.wait()
 while True:
  c,_=ctrl.accept()
  budget=u=None
  try:
   c.settimeout(4)
   if live_bundle:
    pem,current=client_pins()
    if not current:continue
    if current-pins:
     ctx.load_verify_locations(cadata=pem)
     pins.update(current)
   with ctx.wrap_socket(c,server_side=True) as conn:
    peer=conn.getpeercert(binary_form=True)
    if not allowed(peer):continue
    requested=conn.recv(1)
    if requested not in (b'B',b'R') or udp is not None or not sessions.empty():continue
    budget=Meter(hashlib.sha256(peer).hexdigest(),'MPTCP') if managed else None
    # Old clients only send the mode. They acquire slots on authenticated traffic.
    declared=0
    if budget and conn.selected_alpn_protocol()=='linkfusion-links/1':
     declared=int.from_bytes(conn.recv(1),'big')
     if not budget.claim(declared):
      conn.sendall(f'LIMIT {budget.max_links}\n'.encode())
      continue
    elif budget and not budget.claim(1):continue
    key=os.urandom(64)
    u=s.socket(2,2)
    u.setsockopt(s.SOL_SOCKET,s.SO_RCVBUF,2097152)
    u.setsockopt(s.SOL_SOCKET,s.SO_REUSEADDR,1)
    u.bind(('',port))
    conn.sendall(key+pw.encode())
    sessions.put((key,u,requested,peer,budget,declared))
    budget=u=None
    notify.send(b'1')
  except (OSError,ValueError):pass
  finally:
   if budget:budget.close()
   if u:u.close()
   c.close()
threading.Thread(target=welcome,daemon=True).start()

os.unshare(os.CLONE_NEWNET)
fd=os.open('/dev/net/tun',os.O_RDWR)
fcntl.ioctl(fd,0x400454ca,struct.pack('16sH',b'lab0',0x1001))
for cmd in ['link set lo up','link set lab0 mtu 1250 up','addr add 10.77.0.1/16 dev lab0','mptcp limits set subflows 8']:
 sp.run(['/usr/sbin/ip']+cmd.split(),check=True)
open('/proc/sys/net/mptcp/stale_loss_cnt','w').write('1')
os.setgroups([]);os.setgid(gid);os.setuid(uid)
srv=s.socket(2,1,262);srv.bind(('10.77.0.1',5510));srv.listen()
udp=meter=None
gate.set()
def clear():
 global udp,meter
 if meter:meter.close()
 meter=None
 if udp:udp.close()
 udp=None
def send(j,b,path):
 global counter
 counter+=1
 n=struct.pack('!IQ',j,counter)
 try:
  packet=n+tx.encrypt(n,b,None)
  if mode==b'R' and not b.startswith(b'ping'):
   targets=list(peers.values())
  else:targets=[peers[path]]
  for addr in targets:
   if meter and not meter.charge(len(packet)+28,upload=False):return
   udp.sendto(packet,addr)
 except OSError:pass
def check():
 now=time.monotonic()
 good=[j for j in peers if now-alive[j]<.16]
 for j in peers:
  if j not in good and j not in down and good:
   down.add(j)
   fallback=next((k for k in selected if k in good),good[0])
   for stamp,lane,b in list(cache[j]):
    if now-stamp<.34:send(lane,b,fallback)
   cache[j].clear()
 return good
while box.poll() is None:
 for obj in select.select([fd,wake,srv]+([udp] if udp else []),[],[],.025 if udp else 1)[0]:
  if obj is wake:
   wake.recv(1);clear()
   key,udp,mode,active_peer,meter,declared=sessions.get();revision=0
   next_auth=0
   rx,tx=AESGCM(key[:32]),AESGCM(key[32:])
   peers={};alive={};down=set();replay={};counter=0;selected=();pick_rev=0
   cache=collections.defaultdict(lambda:collections.deque(maxlen=1400))
   last=time.monotonic()
  elif obj==srv:
   c,addr=srv.accept()
   try:requests.put_nowait(c)
   except queue.Full:c.close()
  elif obj is udp:
   d,addr=udp.recvfrom(1600)
   if len(d)<29:continue
   try:b=rx.decrypt(d[:12],d[12:],None)
   except Exception:continue
   j,num=struct.unpack('!IQ',d[:12])
   if not 1<=j<=(declared or 8):continue
   if meter and not meter.claim(j):continue
   top,seen=replay.setdefault(j,(0,set()))
   if num in seen or num<=top-4096:continue
   if meter and not meter.charge(len(d)+28,upload=True):
    clear()
    continue
   seen.add(num);top=max(top,num)
   replay[j]=(top,seen if len(seen)<8192 else {x for x in seen if x>top-4096})
   last=time.monotonic()
   if b==b'bye':clear();continue
   if b.startswith(b'pick') and 12<=len(b)<=20:
    rev=struct.unpack('!Q',b[4:12])[0]
    group=tuple(b[12:])
    if addr!=peers.get(j) or any(k not in peers for k in group):continue
    if rev>pick_rev:
     pick_rev=rev;selected=group;cache.clear()
    if rev==pick_rev and group==selected:send(j,b,j)
    continue
   if b.startswith(b'ping') and len(b)==21:
    rev,desired=struct.unpack('!Qc',b[12:])
    if rev>revision and desired in (b'B',b'R'):
     revision=rev;mode=desired;cache.clear();down.clear()
    peers[j]=addr;alive[j]=last;down.discard(j)
    send(j,b[:12]+struct.pack('!Qc',revision,mode),j);continue
   if len(b)<20 or b[16:20]!=bytes([10,77,0,1]) or b[12:16]!=bytes([10,77,j,2]):continue
   # A redirected packet may arrive on another registered path.
   if meter and addr not in peers.values():continue
   if addr==peers.get(j):alive[j]=last;down.discard(j)
   os.write(fd,b)
  elif obj==fd:
   b=os.read(fd,1600)
   if not udp:continue
   j=b[18]
   if j not in peers:continue
   path=j
   # Keep TCP acknowledgements on the original path when possible.
   offset=(b[0]&15)*4
   ack=len(b)>=offset+20 and b[9]==6 and b[offset+13]==16 and offset+(b[offset+12]>>4)*4==len(b)
   if mode!=b'R' and selected and not ack:
    path=next((k for k in (j,)+selected if k in selected and k not in down),j)
   if path in down:
    path=next((k for k in peers if k not in down),j)
   if mode!=b'R':cache[path].append((time.monotonic(),j,b))
   send(j,b,path)
 if udp:
  if time.monotonic()>=next_auth:
   if not allowed(active_peer) or (meter and not meter.refresh()):
    clear()
    continue
   next_auth=time.monotonic()+1
  if mode!=b'R':check()
  if time.monotonic()-last>90:clear()
