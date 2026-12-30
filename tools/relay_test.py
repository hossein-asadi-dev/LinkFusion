"""Run from the repository root with the temporary relay benchmark enabled."""
import os, sys, pathlib, time, subprocess, threading, queue, statistics
client = pathlib.Path(__file__).resolve().parents[1] / 'client'
sys.path.insert(0,str(client))
import network_tasks
from relay_bench import transfer
if not os.getenv('LINKFUSION_RELAY'):raise SystemExit('Set LINKFUSION_RELAY to a saved config name.')
os.environ['LINKFUSION_PROXY_PORT']='18766'
names = {name:ip for ip,(_,name) in network_tasks.interfaces().items()}
ips = [names[n] for n in sys.argv[2:]]
mode = sys.argv[1]
assert mode in ('udp','mptcp') and ips
if mode=='udp':
    os.environ['LINKFUSION_SESSION_BENCH']='1'
print(mode, ips, flush=True)
args = [sys.executable,'-B',str(client/(mode+'.py'))]
if mode=='mptcp':
    args.append('--control')
p = subprocess.Popen(args+ips,stdin=-1,stdout=-1)
events = queue.Queue()
def read():
    for line in p.stdout:
        if line.startswith((b'ready',b'failed')):
            events.put(line.strip())
    events.put(b'exit')
threading.Thread(target=read,daemon=True).start()


try:
    state=events.get(timeout=65)
    if state!=b'ready':raise RuntimeError(state)
    time.sleep(2)
    transfer(b'U',1024)  # Warm up the tunnel before measuring.
    # A one-byte upload completes when the relay acknowledges it.
    # Convert Mbps back to milliseconds, excluding CONNECT setup.
    delays = [0.008 / transfer(b'U',1) for _ in range(3)]
    print('Application RTT (ms)', delays, 'median', statistics.median(delays), flush=True)
    for kind in (b'U',b'D'):
        rates=[]
        for _ in range(3):
            try:
                speed=transfer(kind,1000000 if kind==b'U' else 2000000)
                print(kind,round(speed,3),flush=True)
                rates.append(speed)
            except (OSError,RuntimeError,EOFError) as e:
                print(kind,repr(e),flush=True)
        if rates:print('median',kind,statistics.median(rates),flush=True)
finally:
    p.stdin.close()
    if mode=='udp' and p.poll() is None:p.terminate()
    try:p.wait(10)
    except subprocess.TimeoutExpired:p.terminate()
