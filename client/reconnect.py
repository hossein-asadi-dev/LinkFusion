"""Desktop session owner. Keep UDP routing and its guard alive across workers."""
import ctypes
import os
from pathlib import Path
import queue
import socket
import subprocess as sp
import sys
import threading
import time

DELAYS = (3, 5, 10, 30)
SCRIPTS = {'UDP': 'udp.py', 'MPTCP': 'mptcp.py', 'SSH': 'dual.py'}


def countdown(attempt, stop, announce):
    for remaining in range(DELAYS[min(attempt, len(DELAYS)-1)], 0, -1):
        announce('retry', attempt+1, remaining)
        if stop.wait(1):
            return False
    announce('retry', attempt+1, 0)
    return True


def permanent(reason):
    return reason.startswith(('Daily data limit', 'Usage log unavailable', 'Config limit:',
                              'Access revoked', 'Windows routing was not approved',
                              'Kill Switch setup failed', 'Full Tunnel requires'))


# The heartbeat thread reports hotspot clients while the main thread sends
# transport telemetry. Keep each complete control line under the same lock.
_output_lock = threading.Lock()


def announce(*args):
    with _output_lock:
        print(*args, flush=True)


def read_exact(n):
    buf = b''
    while len(buf) < n:
        part = os.read(sys.stdin.fileno(), n-len(buf))
        if not part:
            break
        buf += part
    return buf


def start_listener(sock, handler):
    # A Windows socket can be associated with only one completion port.
    # Accept on the shared socket without IOCP. Each accepted socket belongs
    # exclusively to the current worker and can use asyncio's Proactor.
    import asyncio
    loop = asyncio.get_running_loop()
    sock.listen(128)
    sock.settimeout(.3)

    async def attach(conn):
        reader = asyncio.StreamReader()
        protocol = asyncio.StreamReaderProtocol(reader, handler)
        try:
            await loop.connect_accepted_socket(lambda: protocol, conn)
        except BaseException:
            conn.close()
            raise

    def accept():
        while not loop.is_closed():
            try:
                conn, _ = sock.accept()
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue
            except OSError:
                return
            conn.setblocking(False)
            try:
                loop.call_soon_threadsafe(lambda c=conn: loop.create_task(attach(c)))
            except RuntimeError:
                conn.close()
                return
    threading.Thread(target=accept, daemon=True).start()
    return sock


class Session:
    def __init__(self, mode, args):
        self.mode = mode
        self.args = args
        self.stop = threading.Event()
        self.manual = False
        self.child = self.route = self.listener = None
        self.events = queue.Queue()
        self.established = False
        self.active = False
        self.attempt = 0
        self.reason = ''
        self.protect = '--protect' in args

    def controls(self):
        try:
            while not self.stop.is_set():
                cmd = read_exact(1)
                if cmd in (b'', b'!'):
                    self.manual = cmd == b'!'
                    return
                if cmd in (b'H', b'J') and self.route:
                    self.route.share_command(cmd, read_exact)
                    continue
                count = {b'H': 32, b'S': 9, b'V': 9}.get(cmd, 0)
                data = read_exact(count)
                if len(data) != count:
                    return
                if cmd in (b'B', b'R'):
                    self.protect = cmd == b'R'
                child = self.child
                if child and self.active:
                    try:
                        child.stdin.write(cmd+data)
                        child.stdin.flush()
                    except (OSError, ValueError):
                        pass
        finally:
            self.stop.set()

    def launch(self):
        import LinkFusionTun
        args = list(self.args)
        if self.mode == 'MPTCP':
            args = [x for x in args if x != '--protect']
            if self.protect:
                args.append('--protect')
        if self.listener:
            args.append('--shared-listener')
        script = Path(__file__).with_name(SCRIPTS[self.mode])
        self.child = p = sp.Popen([sys.executable, '-B', str(script), *args],
            stdin=sp.PIPE, stdout=sp.PIPE, creationflags=sp.CREATE_NO_WINDOW)
        p.job = LinkFusionTun.own_proxy(p)
        if self.listener:
            data = self.listener.share(p.pid)
            p.stdin.write(len(data).to_bytes(2, 'big') + data)
            p.stdin.flush()

        def output():
            for line in p.stdout:
                self.events.put((p, line.rstrip()))
            self.events.put((p, None))
        threading.Thread(target=output, daemon=True).start()

    def retire(self):
        p, self.child = self.child, None
        self.active = False
        if not p:
            return
        try:
            if p.poll() is None:
                try:
                    if self.manual and '--kill-switch' in self.args and not self.route:
                        p.stdin.write(b'!')
                    p.stdin.close()
                except OSError:
                    pass
                try:
                    p.wait(timeout=25 if self.mode == 'MPTCP' else 6)
                except sp.TimeoutExpired:
                    p.kill()
                    p.wait()
        finally:
            if getattr(p, 'job', None):
                ctypes.WinDLL('kernel32').CloseHandle(ctypes.c_void_p(p.job))

    def monitor(self):
        def failed(reason):
            self.reason = reason
            self.stop.set()
        self.route.monitor(failed, heartbeat_only=True)

    def serve(self, address):
        self.launch()
        errors = 0
        check_at = time.monotonic() + 3
        failure = 'Transport disconnected'
        while not self.stop.is_set():
            if self.route and self.active and time.monotonic() >= check_at:
                errors = 0 if self.route.healthy() else errors+1
                check_at = time.monotonic()+3
                if errors >= 2:
                    # Keep the existing handshake during the first recovery probe.
                    self.active = False
                    if not countdown(self.attempt, self.stop, announce):
                        return ''
                    self.attempt += 1
                    if not self.route.healthy():
                        return 'Tunnel unreachable'
                    errors = 0
                    self.attempt = 0
                    self.active = True
                    announce('ready')
                    check_at = time.monotonic()+3
                continue
            try:
                owner, line = self.events.get(timeout=.2)
            except queue.Empty:
                continue
            if owner is not self.child:
                continue
            if line is None:
                return failure
            if line.startswith(b'failed '):
                failure = line[7:].decode(errors='replace')
            elif line.startswith(b'ready'):
                if self.route:
                    if not self.established:
                        self.route.start(address, 'udp')
                        threading.Thread(target=self.monitor, daemon=True).start()
                    elif not self.route.healthy():
                        return 'Tunnel unreachable'
                if self.stop.is_set():
                    return ''
                self.established = self.active = True
                self.attempt = 0
                check_at = time.monotonic()+3
                announce('ready')
            elif self.active:
                announce(line.decode(errors='replace'))
        return ''

    def run(self):
        import relay_profiles
        import windows_routing
        profile = os.environ['LINKFUSION_RELAY']
        config = relay_profiles.connection(profile, self.mode)
        if self.mode == 'UDP' and '--tun' in self.args:
            self.route = windows_routing.Routing('--full' in self.args, '--kill-switch' in self.args)
            self.route.emit = announce
            # Reserve the SOCKS endpoint through every outage, including backoff.
            self.listener = socket.socket()
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self.listener.bind(('127.0.0.1', 18765))
        threading.Thread(target=self.controls, daemon=True).start()
        try:
            while not self.stop.is_set():
                if relay_profiles.connection(profile, self.mode) != config:
                    raise RuntimeError('Profile changed. Apply the new configuration.')
                try:
                    reason = self.serve(config['server'])
                finally:
                    self.retire()
                if self.stop.is_set():
                    break
                if not self.established or permanent(reason):
                    raise RuntimeError(reason)
                if not countdown(self.attempt, self.stop, announce):
                    break
                self.attempt += 1
            if self.reason:
                raise RuntimeError(self.reason)
        finally:
            self.stop.set()
            if self.route:
                self.route.close(manual=self.manual)
                self.listener.close()


if __name__ == '__main__':
    try:
        Session(sys.argv[1], sys.argv[2:]).run()
    except Exception as exc:
        announce('failed', str(exc)[:150] or type(exc).__name__)
        sys.exit(1)
