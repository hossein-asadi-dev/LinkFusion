"""Network tasks. These functions never call Tk."""
import os
import subprocess as sp
import tempfile
import time
import ipaddress

SCAN = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
foreach ($nic in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
 if ($nic.OperationalStatus -ne 'Up' -or $nic.Name -eq 'LinkFusion-TUN' -or
     $nic.Description -like 'Microsoft Wi-Fi Direct Virtual Adapter*') {continue}
 $props=$nic.GetIPProperties()
 if (!($props.GatewayAddresses | Where-Object {$_.Address.AddressFamily -eq 'InterNetwork'})) {continue}
 foreach ($addr in $props.UnicastAddresses) {
  if ($addr.Address.AddressFamily -eq 'InterNetwork') { $addr.Address.IPAddressToString+' '+$props.GetIPv4Properties().Index+' '+$nic.Name }
 }
}
"""

def interfaces():
    result = sp.check_output(['powershell.exe','-NoProfile','-NonInteractive','-Command',SCAN],
                             encoding='utf8', timeout=12, stderr=sp.DEVNULL,
                             creationflags=sp.CREATE_NO_WINDOW)
    return {str(ipaddress.IPv4Address(ip)):(int(index),name) for ip,index,name in
            (line.split(' ',2) for line in result.splitlines() if line.strip())}

def adapters():
    return {ip:name for ip,(_,name) in interfaces().items()
            if not ipaddress.IPv4Address(ip).is_link_local}

def transfer(upload, size, proxy, cancel, timeout=None):
    # Link Test and routing checks keep their existing endpoint.
    target = getattr(cancel, 'backend', os.getenv('LINKFUSION_SPEED_TEST'))
    if proxy and timeout is None and target == 'Relay':
        import relay_bench
        from urllib.parse import urlsplit
        return relay_bench.transfer(b'U' if upload else b'D', size, urlsplit(proxy).port, cancel)
    if proxy and timeout is None and target == 'MCI':
        import mci
        return mci.transfer(upload, size, proxy, cancel)
    endpoint = 'https://speed.cloudflare.com/'
    cmd = ['curl.exe','-q','-sS','--connect-timeout','8','--max-time',str(timeout or (14 if upload else 35)),
           '--proxy',proxy or '','--noproxy','localhost.invalid' if proxy else '*','-o',os.devnull,
           '-w','%{http_code} %{size_download} %{size_upload} %{time_total}',
           '-H','Cache-Control: no-cache']
    if proxy is None:cmd.append('-4')
    with tempfile.TemporaryFile() as body:
        if upload:
            body.write(os.urandom(size))
            body.seek(0)
            cmd.extend(['-H','Content-Type: application/octet-stream','-H','Expect:',
                        '--data-binary','@-',endpoint+'__up'])
        else:
            cmd.append(endpoint+'__down?bytes='+str(size))
        with sp.Popen(cmd, stdin=body, stdout=sp.PIPE, stderr=sp.DEVNULL,
                      creationflags=sp.CREATE_NO_WINDOW) as p:
            while p.poll() is None:
                if cancel.wait(.08):
                    p.kill()
                    p.wait()
                    return None
            if p.returncode == 28:
                raise TimeoutError('Timed out waiting for a response.')
            if p.returncode:
                raise RuntimeError(f'Network error (curl {p.returncode}).')
            code,down,up,elapsed = p.stdout.read().decode().split()
            if not code.startswith('2'):
                raise RuntimeError(f'Cloudflare returned HTTP {code}.')
            if int(up if upload else down)!=size or float(elapsed)<=0:
                raise RuntimeError('Incomplete transfer.')
            return size*8e-6/float(elapsed)

def measure(cancel, emit, proxy='http://127.0.0.1:18765'):
    errors = []
    results = set()
    for index, sizes in enumerate(((8000000,), (64000, 192000, 512000, 1232000, 2000000))):
        if cancel.is_set():
            return
        emit('phase', index)
        completed = 0
        for size in sizes:
            if cancel.is_set():
                return
            try:
                speed = transfer(bool(index), size, proxy, cancel)
            except (OSError, ValueError, RuntimeError) as exc:
                if cancel.is_set():
                    return
                name = ('Download', 'Upload')[index]
                if completed:
                    errors.append(f'Upload estimate ({completed//1000} KB)')
                else:
                    reason = 'timed out' if isinstance(exc, TimeoutError) else str(exc)
                    errors.append(f'{name} {reason}')
                break
            if cancel.is_set() or speed is None:
                return
            completed = size
            results.add(index)
            emit('result', (index, speed))
            # Stop scaling once the sample takes long enough for a useful reading.
            if index and size * 8e-6 / speed >= 3:
                break
    if errors:
        emit('error', 'Both tests failed. Check tunnel.' if not results else ' / '.join(errors))
    else:
        emit('done', time.strftime('%H:%M:%S'))
