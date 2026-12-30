import socket as s,threading,select,subprocess
def handle(c):
 try:
  with c,s.socket(2,1,262) as remote:
   remote.settimeout(12)
   remote.connect(('10.77.0.1',5510))
   remote.settimeout(30);c.settimeout(30)
   while True:
    ready=select.select([c,remote],[],[],450)[0]
    if not ready:return
    for src in ready:
     data=src.recv(65536)
     if not data:return
     (c if src==remote else remote).sendall(data)
 except OSError:pass
def stats():
 import time
 while True:
  time.sleep(3)
  out=subprocess.getoutput('ss -Mni')
  if 'subflows_total:' in out:print('Subflows',sorted(set(x.split()[0] for x in out.split('subflows_total:')[1:])),flush=True)
threading.Thread(target=stats,daemon=True).start()
l=s.socket();l.bind(('10.0.2.15',8999));l.listen(128)
print('GUEST READY',flush=True)
while True:
 c,_=l.accept();threading.Thread(target=handle,args=(c,),daemon=True).start()
