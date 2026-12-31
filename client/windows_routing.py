"""Unprivileged TUN supervisor shared by both client transports."""
import ctypes
import json
import os
from pathlib import Path
import secrets
import select
import socket
import subprocess as sp
import sys
import threading
import time
import LinkFusionTun as helper


def adapter_state():
    # Check for another instance before UAC, then require our exact address.
    cmd = """$ErrorActionPreference='Stop'
    $nic = Get-NetAdapter -IncludeHidden | Where-Object Name -eq 'LinkFusion-TUN'
    if (!$nic) {
        $reserved = Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -like '172.27.243.*'
        $split = Get-NetRoute -AddressFamily IPv4 | Where-Object DestinationPrefix -in '0.0.0.0/1','128.0.0.0/1'
        if ($reserved -or $split) {'conflict'} else {'absent'}
    }
    elseif ($nic.Status -eq 'Up' -and (Get-NetIPAddress -InterfaceIndex $nic.ifIndex -AddressFamily IPv4).IPAddress -contains '172.27.243.1') {'up'}
    else {'busy'}"""
    try:
        return sp.check_output(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', cmd],
                               timeout=20, creationflags=sp.CREATE_NO_WINDOW).strip()
    except sp.TimeoutExpired:
        raise RuntimeError('Windows adapter check timed out. Try connecting again.') from None


def has_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((helper.TUN4, 0))
            return True
        except OSError:
            return False


def reachable(proxy, bind_tun=False, domestic=False):
    cmd = ['curl.exe', '-q', '--silent', '--fail', '--max-time', '5',
           '--proxy', 'http://127.0.0.1:18765' if proxy else '',
           '--noproxy', 'localhost.invalid' if proxy else '*',
           '-4', '-o', os.devnull, 'https://speed.cloudflare.com/__down?bytes=1']
    if domestic:
        cmd[-1:] = ['--head', 'https://www.aparat.com/']
    if bind_tun:
        cmd[2:2] = ['--interface', helper.TUN4]
    return sp.run(cmd, timeout=7, creationflags=sp.CREATE_NO_WINDOW).returncode == 0


def run_elevated(*arguments):
    args = sp.list2cmdline(['-I','-S',str(Path(helper.__file__).resolve()),*arguments])
    launch = ctypes.windll.shell32.ShellExecuteW
    launch.restype = ctypes.c_ssize_t
    if launch(None,'runas',sys._base_executable,args,None,0) <= 32:
        raise PermissionError('Windows routing was not approved')


def elevate(port, token, address, mode):
    run_elevated(str(os.getpid()),address,mode,str(port),token.hex())


class Routing:
    def __init__(self, full=False, guard=False):
        if guard and not full:
            raise ValueError('Kill Switch requires Full Tunnel')
        self.full = full
        self.split = full and os.getenv('LINKFUSION_RELAY', '').lower() == 'joker-blue'
        self.guard = guard
        self.stopped = threading.Event()
        self.channel = None
        self.lock = threading.Lock()
        self.sharing = None
        self.emit = lambda line: print(line, flush=True)

    def close(self, manual=False):
        self.stopped.set()
        with self.lock:
            if self.channel is not None:
                try:
                    if self.guard and manual:
                        self.channel.sendall(b'D')
                    self.channel.shutdown(socket.SHUT_WR)
                    self.channel.settimeout((14 if self.guard else 4) + (13 if self.sharing else 0))
                    self.channel.recv(1)  # EOF after the helper has stopped sing-box.
                except OSError:
                    pass
                self.channel.close()
                self.channel = None

    def healthy(self, proxy=False):
        if reachable(proxy, self.full and not proxy):
            return True
        return self.split and reachable(proxy, not proxy, domestic=True)

    def start(self, address, mode):
        if os.getenv('LINKFUSION_PROXY_PORT','18765') != '18765':
            raise ValueError('Windows routing requires proxy port 18765')
        helper.binary()
        if adapter_state() != b'absent':
            raise RuntimeError('Conflicting adapter or VPN route. Windows routing was skipped.')
        if self.stopped.is_set():return
        if not self.healthy(True):
            raise RuntimeError('Proxy failed the Internet check. Windows routing was skipped.')
        if self.full:
            import full_transport
            try:
                dns_ok = full_transport.probe_udp()
            except OSError:
                dns_ok = False
            if not dns_ok and not (self.split and full_transport.probe_udp(domestic=True)):
                raise RuntimeError('Full Tunnel requires UDP DNS support on this relay.')
            mode += '-guard' if self.guard else '-full'
        if self.stopped.is_set():
            return
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(40)
            token = secrets.token_bytes(32)
            elevate(listener.getsockname()[1], token, address, mode)
            channel, _ = listener.accept()
        try:
            channel.settimeout(3)
            with channel.makefile('rb', buffering=0) as stream:
                received = b''
                while len(received) < len(token):
                    part = stream.read(len(token)-len(received))
                    if not part:
                        break
                    received += part
            if received != token:
                raise RuntimeError('Wrong routing helper')
            with self.lock:
                if self.stopped.is_set():
                    channel.close()
                    return
                self.channel = channel
                channel.sendall(b'G')
            deadline = time.monotonic()+20
            attempts = 0
            while time.monotonic() < deadline and not self.stopped.is_set():
                if select.select([channel], [], [], .25)[0]:
                    raise RuntimeError('Windows routing helper exited during startup')
                channel.sendall(b'.')
                ready = has_address() if self.full else adapter_state() == b'up'
                if ready:
                    if not self.healthy():
                        attempts += 1
                        if self.full and attempts < 3:
                            time.sleep(.6)
                            continue
                        raise RuntimeError('Tunnel failed the Internet check. Routing stopped.')
                    if self.guard:
                        with self.lock:
                            if self.stopped.is_set():
                                return
                            channel.settimeout(25)
                            channel.sendall(b'A')
                            if channel.recv(1) != b'K':
                                raise RuntimeError('Kill Switch setup failed. Check Windows Firewall.')
                            channel.settimeout(3)
                        if not self.healthy() and not self.healthy():
                            raise RuntimeError('Kill Switch active. Connection failed. Select Disconnect to release.')
                    return
            raise RuntimeError('TUN adapter did not start')
        except BaseException:
            self.close()
            channel.close()
            raise

    def share_command(self, command, read):
        # Only the app's private stdin control pipe carries the secret.
        data = b''
        if command == b'H':
            while len(data) < 32:
                chunk = read(32-len(data))
                if not chunk:
                    return
                data += chunk
            if any(ch not in b'0123456789abcdef' for ch in data):
                return
        elif command != b'J':
            return
        with self.lock:
            if not self.full or self.stopped.is_set() or self.channel is None:
                return
            try:
                self.exchange(command+data)
            except OSError:
                # The monitor owns transport failure handling.
                self.channel.close()

    def exchange(self, request):
        self.channel.sendall(request)
        code = self.channel.recv(1)
        if not code:
            raise ConnectionError('Routing helper stopped during sharing')
        if self.sharing != code or request != b'S':
            self.sharing = code
            self.emit('hotspot '+code.decode('ascii'))

        if request == b'S':
            size = int.from_bytes(self.read_exact(2), 'big')
            data = self.read_exact(size)
            if code.isdigit():
                try:
                    report = json.loads(data) if data else {}
                except (ValueError, RecursionError):
                    report = {}
                self.emit('hotspot-devices '+json.dumps(report, ensure_ascii=True))

    def read_exact(self, size):
        data = bytearray()
        while len(data) < size:
            part = self.channel.recv(size-len(data))
            if not part:
                raise ConnectionError('Routing helper closed')
            data.extend(part)
        return bytes(data)

    def monitor(self, failed, heartbeat_only=False):
        errors = 0
        try:
            next_check = time.monotonic()+3
            while not self.stopped.wait(1 if self.sharing and self.sharing.isdigit() else 3):
                with self.lock:
                    if self.stopped.is_set():
                        return
                    channel = self.channel
                    if channel is None or select.select([channel], [], [], 0)[0]:
                        raise ConnectionError('Windows routing helper stopped')
                    if self.sharing and (self.sharing in (b'W', b'Q') or self.sharing.isdigit()):
                        self.exchange(b'S')
                    else:
                        channel.sendall(b'.')
                if heartbeat_only:
                    continue
                if self.sharing and self.sharing.isdigit() and time.monotonic() < next_check:
                    continue
                errors = 0 if self.healthy() else errors+1
                next_check = time.monotonic()+3
                if errors >= 2:
                    raise ConnectionError('Tunnel unreachable. Windows routing stopped.')
        except (OSError, ValueError, sp.SubprocessError) as error:
            if not self.stopped.is_set():
                self.close()
                failed(str(error))


if __name__ == '__main__' and sys.argv[1:] == ['--unlock']:
    run_elevated('--unlock')
