"""Tie the local proxy and the WSL guest to their owning tunnel process."""
from LinkFusionTun import own_proxy
import socket
import time

# WSL's host process may exit without forwarding termination to the Linux guest.
# The guest's supervisor owns only its direct QEMU child.
SUPERVISOR = """
import subprocess,sys,select
vm=subprocess.Popen(sys.argv[1:],stdin=subprocess.DEVNULL)
try:
 while vm.poll() is None:
  if select.select([sys.stdin],[],[],.25)[0] and not sys.stdin.buffer.read(1):
   break
finally:
 if vm.poll() is None:
  vm.terminate()
  try:vm.wait(timeout=2)
  except subprocess.TimeoutExpired:vm.kill();vm.wait()
"""

def reserve_proxy(port=18765):
    for attempt in range(16):
        with socket.socket() as test:
            test.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            try:
                test.bind(('127.0.0.1',port))
                return
            except OSError:
                if attempt==15:raise RuntimeError(f'Proxy port {port} is already in use')
        time.sleep(.2)
