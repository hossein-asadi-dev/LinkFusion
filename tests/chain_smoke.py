"""Run on Linux from an isolated staging directory with the chain modules.
Only SSH launch and the final TCP destination are substituted.
"""
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def endpoint():
    with socket.socket(type=socket.SOCK_DGRAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def peer(role, root):
    import chain
    import dual
    original = chain.route

    def route(name):
        profile, _, port = original(name, root)
        return profile, str(root / name), port

    chain.route = route
    if role in ('first', 'second'):
        launch = asyncio.create_subprocess_exec
        target = 'entry' if role == 'first' else 'exit'

        async def local_ssh(*cmd, **kwargs):
            assert cmd[0] == 'ssh' and cmd[-1] == '1'
            return await launch(sys.executable, '-B', __file__, target, str(root), **kwargs)

        asyncio.create_subprocess_exec = local_ssh
        chain.main('exit-client', role)
        return

    class LocalSocket(socket.socket):
        def bind(self, addr):
            if self.family == socket.AF_INET and addr[0] == '':
                addr = ('127.0.0.1', addr[1])
            return super().bind(addr)

    socket.socket = LocalSocket
    if role == 'entry':
        async def reject_direct(*args, **kwargs):
            raise AssertionError('Unexpected direct connection')
        asyncio.open_connection = reject_direct
        os.environ['SSH_ORIGINAL_COMMAND'] = '1'
        chain.main('entry', 'second')
    else:
        os.environ['LINKFUSION_UDP_PORT'] = str(route('exit')[2])
        sys.argv = ['udp.py', '1']
        import udp

        async def echo(i, host, port):
            assert (host, port) == ('1.1.1.1', 443)
            class Echo:
                def write(self, data):
                    self.data = data

                async def drain(self):
                    await dual.send(i, self.data)

                def close(self):
                    dual.streams.pop(i, None)
            dual.streams[i] = Echo()
            await dual.send(i, b'OK')

        dual.connect = echo
        asyncio.run(udp.run())


def test(root):
    (root / 'profiles').mkdir()
    key = Ed25519PrivateKey.generate()
    credentials = dict(udp_key=key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.OpenSSH,
                       ser.NoEncryption()).decode(), known_hosts='127.0.0.1 ' +
                       key.public_key().public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH).decode())
    ports = {name: endpoint() for name in ('first', 'second', 'exit')}
    for name, target in [('first', 'second'), ('second', 'exit'), ('exit', 'exit')]:
        config = dict(profile=target, protocol='udp', fallback_direct=False, udp_port=ports[name])
        (root / (name + '.json')).write_text(json.dumps(config))
        profile = dict(name=name, server='127.0.0.1', udp_port=ports[name], keys=credentials)
        (root / 'profiles' / (name + '.json')).write_text(json.dumps(
            dict(format='LinkFusion/plain/1', profile=profile)))
    processes = []
    try:
        for name in ('second', 'first'):
            p = subprocess.Popen([sys.executable, '-B', __file__, name, str(root)],
                                 stdout=subprocess.PIPE, start_new_session=True)
            processes.append(p)
            assert p.stdout.readline().strip() == b'ready'
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(8)
            s.connect(str(root / 'first'))
            s.sendall(b'CONNECT 1.1.1.1:443 HTTP/1.1\r\n\r\n')
            stream = s.makefile('rb')
            assert stream.readline().startswith(b'HTTP/1.1 200')
            assert stream.readline() == b'\r\n'
            payload = os.urandom(131072)
            s.sendall(payload)
            assert stream.read(len(payload)) == payload
            print('Two UDP hops: 128 KiB echo OK')
            os.killpg(processes[0].pid, 15)
            processes[0].wait(timeout=3)
            assert stream.read(1) == b''
            print('Upstream termination closed the established stream')
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(8)
            s.connect(str(root / 'first'))
            s.sendall(b'CONNECT 1.1.1.1:443 HTTP/1.1\r\n\r\n')
            assert s.makefile('rb').readline().startswith(b'HTTP/1.1 502')
            print('New stream rejected while upstream offline')
    finally:
        for p in processes:
            if p.poll() is None:
                os.killpg(p.pid, 15)
                p.wait(timeout=3)


if __name__ == '__main__':
    os.umask(0o077)
    if len(sys.argv) > 1:
        peer(sys.argv[1], Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory() as folder:
            test(Path(folder))
