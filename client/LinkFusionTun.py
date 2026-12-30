"""Isolated Windows routing helper. The elevated entry point uses only stdlib."""
import base64
import ctypes as c
from ctypes import wintypes as w
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import queue
import signal
import socket
import subprocess as sp
import sys
import time
import threading

HASH = 'A6537F3611A5B3859569D4669CC25668D6989D90B2345782E8B94754A7FD168C'


def binary():
    exe = Path(os.environ['LOCALAPPDATA'])/'LinkFusionRuntime/sing/sing-box-1.14.12-windows-amd64/sing-box.exe'
    if not exe.is_file() or hashlib.sha256(exe.read_bytes()).hexdigest().upper() != HASH:
        raise ValueError('Missing or unexpected sing-box 1.14.12 build')
    return exe


def config(address, mode, full=False):
    if mode not in ('udp', 'mptcp'):
        raise ValueError('Unsupported routing mode')
    exclude = [str(ipaddress.IPv4Address(address))+'/32', '10.0.0.0/8', '172.16.0.0/12',
               '192.168.0.0/16', '127.0.0.0/8', '169.254.0.0/16', '100.64.0.0/10',
               '224.0.0.0/4', '240.0.0.0/4']
    tun = dict(type='tun', interface_name='LinkFusion-TUN', address=['172.27.243.1/30'],
               mtu=1350, stack='gvisor', auto_route=True, strict_route=False,
               dns_mode='disabled', route_exclude_address=exclude)
    if full:
        tun.update(address=['172.27.243.1/30', 'fd7a:115c:a1e0:77::1/126'],
                   # Accept full-size packets forwarded from the 1500-byte Wi-Fi
                   # Direct interface. The local proxy terminates the IP flow.
                   mtu=1500, strict_route=True, dns_mode='hijack')
        exclude.extend(['::1/128', 'fe80::/10', 'ff00::/8'])
        proxy = dict(type='socks', tag='relay', server='127.0.0.1', server_port=18765,
                     version='5', udp_over_tcp=dict(enabled=True, version=2))
        dns = dict(servers=[dict(type='udp', tag='tunnel-dns', server='1.1.1.1', detour='relay')],
                   final='tunnel-dns', strategy='prefer_ipv4')
        rules = [dict(port=53, action='hijack-dns')]
        return json.dumps(dict(log=dict(level='warn'), dns=dns, inbounds=[tun],
                               outbounds=[proxy], route=dict(auto_detect_interface=True,
                                                            rules=rules, final='relay'))).encode()
    proxy = dict(type='http', tag='relay', server='127.0.0.1', server_port=18765)
    # Both local proxies accept CONNECT. The KCP relay only forwards web TCP.
    rule = dict(network='tcp', action='route', outbound='relay')
    if mode == 'udp':
        rule['port'] = [80, 443]
    rules = [dict(port=53, action='route', outbound='direct'), rule]
    return json.dumps(dict(log=dict(level='warn'), inbounds=[tun],
                           outbounds=[proxy, dict(type='direct', tag='direct')],
                           route=dict(auto_detect_interface=True, rules=rules, final='direct'))).encode()


RULE_GROUP = 'LinkFusion.KillSwitch.v1'
TUN4 = '172.27.243.1'
TUN6 = 'fd7a:115c:a1e0:77::1'


def complement(version, exclusions):
    cls = ipaddress.IPv4Address if version == 4 else ipaddress.IPv6Address
    start, end = 1, (1 << (32 if version == 4 else 128)) - 2
    ranges = []
    for net in sorted(map(ipaddress.ip_network, exclusions)):
        if net.version != version:
            raise ValueError('Address family mismatch')
        if start < int(net.network_address):
            ranges.append(f'{cls(start)}-{cls(int(net.network_address)-1)}')
        start = max(start, int(net.broadcast_address)+1)
    if start <= end:
        ranges.append(f'{cls(start)}-{cls(end)}')
    return ranges


def firewall_plan(address):
    # Match non-TUN source addresses, including adapters added after activation.
    host = str(ipaddress.IPv4Address(address))
    local4 = complement(4, ['127.0.0.0/8', TUN4])
    local6 = complement(6, ['::1', TUN6])
    public4 = complement(4, [host, '10.0.0.0/8', '127.0.0.0/8', '169.254.0.0/16',
                             '172.16.0.0/12', '192.168.0.0/16', '224.0.0.0/3'])
    public6 = complement(6, ['::1', 'fe80::/10', 'ff00::/8'])
    return [dict(name='Internet4', local=local4, remote=public4),
            dict(name='Internet6', local=local6, remote=public6),
            *[dict(name='DNS'+proto, local=local4+local6, remote=['Any'], protocol=proto)
              for proto in ('UDP', 'TCP')]]


FIREWALL = r"""
$ErrorActionPreference = 'Stop'
$plan = [Console]::In.ReadToEnd() | ConvertFrom-Json
$group = $plan.group
function Get-LinkFusionRules([string]$store) {
    Get-NetFirewallRule -PolicyStore $store -Group $group -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -in $plan.names }
}
if ($plan.remove) {
    Get-LinkFusionRules PersistentStore | Remove-NetFirewallRule
    if (Get-LinkFusionRules ActiveStore) {throw 'Firewall cleanup incomplete'}
    exit 0
}
if (Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object { $_.Enabled -ne 'True' -or $_.AllowLocalFirewallRules -eq 'False' }) {
    throw 'Windows Firewall must be active with local rules allowed.'
}
$existing = @(Get-LinkFusionRules PersistentStore)
$created = @()
try {
    foreach ($rule in $plan.rules) {
        $name = $group + '.' + $rule.name
        $label = 'LinkFusion Kill Switch ' + $rule.name + ' (' + $plan.relay + ')'
        if ($name -in $existing.Name) {
            if (($existing | Where-Object Name -eq $name).DisplayName -ne $label) {throw 'Release previous guard first'}
            continue
        }
        $opt = @{Name=$name; Group=$group; DisplayName=$label; PolicyStore='PersistentStore'
                 Direction='Outbound'; Action='Block'; Profile='Any'; Enabled='True'
                 LocalAddress=[string[]]$rule.local; RemoteAddress=[string[]]$rule.remote}
        if ($rule.protocol) {$opt.Protocol=$rule.protocol; $opt.RemotePort=53}
        New-NetFirewallRule @opt | Out-Null
        $created += $name
    }
    $effective = @(Get-LinkFusionRules ActiveStore | Where-Object { $_.Enabled -eq 'True' -and $_.Action -eq 'Block' })
    if ($effective.Count -ne $plan.names.Count) {throw 'Inactive firewall rules'}
} catch {
    foreach ($name in $created) {
        Remove-NetFirewallRule -Name $name -PolicyStore PersistentStore -ErrorAction SilentlyContinue
    }
    throw
}
"""


def firewall(address=None):
    rules = firewall_plan(address or '192.0.2.1')
    data = dict(group=RULE_GROUP, rules=rules, names=[RULE_GROUP+'.'+r['name'] for r in rules],
                relay=address, remove=address is None)
    shell = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    sp.run([shell, '-NoProfile', '-NonInteractive', '-Command', FIREWALL],
           input=json.dumps(data).encode(), cwd=os.environ['SystemRoot'], timeout=22,
           creationflags=sp.CREATE_NO_WINDOW, check=True)


def shutdown(child):
    if child.poll() is not None:
        return
    try:
        child.send_signal(signal.CTRL_BREAK_EVENT)
        child.wait(timeout=3)
    except (OSError, sp.TimeoutExpired):
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=2)


class Hotspot:
    """The worker owns its transient WLAN session. EOF also works on a helper crash."""
    def __init__(self, key):
        self.meter = None
        self.pending = queue.Queue(maxsize=1)
        self.collector = None
        self.snapshot = (0, b'')
        self.state = b'W'
        self.waiting = False
        self.closing = False
        self.last = time.monotonic()
        if len(key) != 32 or any(ch not in b'0123456789abcdef' for ch in key):
            raise ValueError('Invalid hotspot session')
        system = Path(os.environ['SystemRoot'])
        shell = system/'System32/WindowsPowerShell/v1.0/powershell.exe'
        script = Path(__file__).with_name('hotspot.ps1').resolve()
        env = dict(os.environ, PSModulePath=str(shell.parent/'Modules'))
        self.process = sp.Popen([shell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy',
                                 'Bypass', '-File', script], cwd=system, env=env,
                                stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL,
                                creationflags=sp.CREATE_NO_WINDOW)
        threading.Thread(target=self.read, daemon=True).start()
        self.process.stdin.write(key+b'\n')
        self.process.stdin.flush()

    def collect(self):
        # Keep native callbacks and both sides of their pipes off the heartbeat thread.
        script = Path(__file__).with_name('hotspot_meter.py').resolve()
        try:
            self.meter = sp.Popen([sys.executable, '-I', '-S', '-B', script],
                                  stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL,
                                  cwd=os.environ['SystemRoot'], creationflags=sp.CREATE_NO_WINDOW)
            with self.meter.stdin as sink, self.meter.stdout as output:
                while not self.closing:
                    data = self.pending.get()
                    if data is None:
                        return
                    sink.write(data+b'\n')
                    sink.flush()
                    line = output.readline(32768)
                    if not line.startswith(b'{') or not line.endswith(b'\n'):
                        return
                    self.snapshot = time.monotonic(), line.strip()
        except (OSError, ValueError):
            self.snapshot = (0, b'')
        finally:
            if self.meter:
                try:
                    self.meter.wait(timeout=1)
                except sp.TimeoutExpired:
                    self.meter.kill()
                    self.meter.wait()

    def measure(self, encoded):
        if self.closing or not encoded or len(encoded) > 65536:
            self.snapshot = (0, b'')
            return
        try:
            data = base64.b64decode(encoded, validate=True)
            if not self.collector or not self.collector.is_alive():
                self.collector = threading.Thread(target=self.collect, daemon=True)
                self.collector.start()
            self.pending.put_nowait(data)
        except queue.Full:
            pass
        except (ValueError, RuntimeError):
            self.snapshot = (0, b'')

    def report(self):
        stamp, data = self.snapshot
        if self.closing or not self.state.isdigit() or time.monotonic()-stamp > 8:
            data = b''
        return len(data).to_bytes(2, 'big') + data

    def read(self):
        with self.process.stdout as out:
            for line in out:
                code = line.strip()
                if code.startswith(b'@'):
                    self.measure(code[1:])
                elif code == b'?':
                    self.waiting = True
                elif len(code) == 1 and code in b'0123456789UTBIFVLXEMRNGK':
                    if self.state != code:
                        self.snapshot = (0, b'')
                    self.state = code
        if self.state == b'W' or self.state.isdigit():
            self.state = b'E'
        if getattr(self, 'collector', None):
            try:
                self.pending.put(None, timeout=.5)
            except queue.Full:
                pass
            self.collector.join(timeout=2)
            if self.meter and self.meter.poll() is None:
                self.meter.kill()

    def pulse(self):
        now = time.monotonic()
        if self.waiting and not self.closing and now-self.last >= 1 and self.process.poll() is None:
            self.waiting = False
            self.last = now
            try:
                self.process.stdin.write(b'.\n')
                self.process.stdin.flush()
            except OSError:
                self.state = b'E'

    def status(self):
        if self.closing:
            rc = self.process.poll()
            return b'Q' if rc is None else b'O' if rc == 0 else b'X'
        return self.state

    def stop(self):
        self.closing = True
        try:
            self.process.stdin.close()
        except OSError:
            pass

    def close(self):
        self.stop()
        try:
            return self.process.wait(timeout=12) == 0
        except sp.TimeoutExpired:
            # Leave the worker alive to finish its finally block on EOF.
            return False


def receive_key(channel):
    channel.settimeout(3)
    try:
        key = b''
        while len(key) < 32:
            part = channel.recv(32-len(key))
            if not part:
                raise ConnectionError('Incomplete hotspot request')
            key += part
        return key
    finally:
        channel.settimeout(.3)


def main():
    if sys.argv[1:] == ['--unlock']:
        try:
            firewall()
        except (OSError, sp.SubprocessError):
            c.windll.user32.MessageBoxW(None, 'Could not release the Kill Switch. Run LinkFusion-Recover.cmd again.', 'LinkFusion', 16)
        else:
            c.windll.user32.MessageBoxW(None, 'LinkFusion Kill Switch released.', 'LinkFusion', 64)
        return
    pid, address, mode, port, token = sys.argv[1:]
    mode, _, option = mode.partition('-')
    payload = config(address, mode, option in ('full', 'guard'))
    hotspot = None
    armed = manual = False
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    parent = kernel.OpenProcess(0x100000, False, int(pid))
    if not parent:
        return
    try:
        with socket.create_connection(('127.0.0.1', int(port)), 3) as channel:
            channel.sendall(bytes.fromhex(token))
            if channel.recv(1) != b'G':
                return
            exe = binary()
            if kernel.WaitForSingleObject(parent, 0) != 258:
                return
            child = sp.Popen([str(exe), 'run', '-c', 'stdin'], stdin=sp.PIPE,
                             cwd=os.environ['SystemRoot'], creationflags=sp.CREATE_NEW_PROCESS_GROUP)
            try:
                # Bind the job before providing the configuration that creates the adapter.
                job = own_proxy(child)
                child.stdin.write(payload)
                child.stdin.close()
                channel.settimeout(.3)
                deadline = time.monotonic() + 20
                while child.poll() is None and kernel.WaitForSingleObject(parent, 0) == 258:
                    try:
                        if hotspot:
                            hotspot.pulse()
                        command = channel.recv(1)
                        if command == b'A' and option == 'guard' and not armed:
                            firewall(address)
                            armed = True
                            channel.sendall(b'K')
                        elif command == b'H' and option in ('full', 'guard'):
                            key = receive_key(channel)
                            if hotspot is not None and hotspot.process.poll() is not None:
                                hotspot.stop()
                                hotspot = None
                            if hotspot is None:
                                try:
                                    hotspot = Hotspot(key)
                                except OSError:
                                    hotspot = None
                                channel.sendall(hotspot.status() if hotspot else b'E')
                            else:
                                channel.sendall(b'B')
                        elif command in (b'S', b'J') and option in ('full', 'guard'):
                            if command == b'J' and hotspot:
                                hotspot.stop()
                            channel.sendall(hotspot.status() if hotspot else b'O')
                            if command == b'S':
                                channel.sendall(hotspot.report() if hotspot else b'\x00\x00')
                        elif command == b'D':
                            manual = True
                            break
                        elif command != b'.':
                            break
                        deadline = time.monotonic() + 20
                    except socket.timeout:
                        if time.monotonic() >= deadline:
                            break
            finally:
                try:
                    clean = not hotspot or hotspot.close()
                    shutdown(child)
                finally:
                    if armed and manual:
                        firewall()
                if not clean:
                    c.windll.user32.MessageBoxW(None, 'Check Mobile hotspot in Windows Settings. Could not confirm shutdown.', 'LinkFusion', 48)
    finally:
        kernel.CloseHandle(parent)

class Limits(c.Structure):
    _fields_ = [('process_time',c.c_longlong),('job_time',c.c_longlong),
                ('flags',w.DWORD),('min_ws',c.c_size_t),('max_ws',c.c_size_t),
                ('count',w.DWORD),('affinity',c.c_size_t),('priority',w.DWORD),
                ('scheduling',w.DWORD),('io',c.c_ulonglong*6),('memory',c.c_size_t*4)]

def own_proxy(child):
    # The non-inherited job handle stays open for this process's lifetime.
    k=c.WinDLL('kernel32',use_last_error=True)
    k.CreateJobObjectW.restype=w.HANDLE
    k.SetInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD]
    k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE]
    k.CloseHandle.argtypes=[w.HANDLE]
    job=k.CreateJobObjectW(None,None)
    if not job:raise c.WinError(c.get_last_error())
    limits=Limits()
    limits.flags=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (k.SetInformationJobObject(job,9,c.byref(limits),c.sizeof(limits))
            and k.AssignProcessToJobObject(job,int(child._handle))):
        error=c.WinError(c.get_last_error())
        k.CloseHandle(job)
        raise error
    return job

if __name__ == '__main__':
    main()
