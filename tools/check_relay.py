"""Exercise a configured MPTCP relay over two UDP sockets without WSL or changing routes.

This opens the relay's single client session. Run only on an idle relay.
"""
import itertools
import os
from pathlib import Path
import select
import socket
import sys
import struct
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def checksum(data):
    total = sum(v for v, in struct.iter_unpack('!H', data))
    while total >> 16:
        total = (total & 0xffff) + (total >> 16)
    return total ^ 0xffff


def echo(index):
    payload = struct.pack('!BBHHH', 8, 0, 0, 123, index) + b'LinkFusion'
    header = struct.pack('!BBHHHBBH4s4s', 0x45, 0, 20 + len(payload), index,
                         0, 64, 1, 0, socket.inet_aton('10.77.1.2'), socket.inet_aton('10.77.0.1'))
    return (header[:10] + struct.pack('!H', checksum(header)) + header[12:] +
            payload[:2] + struct.pack('!H', checksum(payload)) + payload[4:])


def main():
    adapters = sys.argv[1:]
    if len(adapters) not in (0, 2):
        raise SystemExit('Pass either two adapter names or no arguments.')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
    import config_keys, relay_profiles
    settings = relay_profiles.connection(os.environ['LINKFUSION_RELAY'], 'MPTCP')
    if adapters:
        import network_tasks
        devices = {name: (idx, ip) for ip, (idx, name) in network_tasks.interfaces().items()}
        bindings = [devices[name] for name in adapters]
    server = settings['server'], settings['mptcp_port']
    ctx = config_keys.tls_context(settings)
    with socket.create_connection(server, 8) as tcp:
        with ctx.wrap_socket(tcp, server_hostname=config_keys.server_name(settings)) as tls:
            tls.sendall(b'B')
            with tls.makefile('rb') as reader:
                credentials = reader.read(108)
            if len(credentials) != 108:
                raise RuntimeError('No session')
    print('MPTCP relay authenticated', flush=True)
    tx, rx = AESGCM(credentials[:32]), AESGCM(credentials[32:64])
    channels = {i: socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for i in (1, 2)}
    for lane, sock in channels.items():
        if adapters:
            index, ip = bindings[lane-1]
            sock.setsockopt(socket.IPPROTO_IP, getattr(socket, 'IP_UNICAST_IF', 31), struct.pack('!I', index))
            sock.bind((ip, 0))
            print('Path', lane, adapters[lane-1])
        sock.connect(server)
    serial = itertools.count(1)

    def send(lane, data):
        nonce = struct.pack('!IQ', lane, next(serial))
        channels[lane].send(nonce + tx.encrypt(nonce, data, None))

    def check(message, expected, match):
        # Keep both paths alive while waiting, including during higher RTTs.
        # The relay starts replaying cached data after 160 ms of silence.
        next_ping = next_send = 0
        deadline = time.monotonic() + 4
        other = 0
        while time.monotonic() < deadline:
            now = time.monotonic()
            if now >= next_ping:
                for lane in channels:
                    send(lane, b'ping' + struct.pack('!dQc', now, 0, b'B'))
                next_ping = now + .045
            if now >= next_send:
                send(1, message)
                next_send = now + .45
            readable, _, _ = select.select(list(channels.values()), [], [],
                                           max(0, next_ping - time.monotonic()))
            for sock in readable:
                packet = sock.recv(2048)
                data = rx.decrypt(packet[:12], packet[12:], None)
                if match(data):
                    if sock is channels[expected]:
                        if other:
                            print('Additional fallback replies:', other)
                        return
                    other += 1
        raise TimeoutError(f'No reply on path {expected} ({other} fallback replies)')

    try:
        for index, group in enumerate(((2,), (1,), (1, 2), ()), 1):
            pick = b'pick' + struct.pack('!Q', index) + bytes(group)
            check(pick, 1, lambda data: data == pick)
            expected = 2 if group == (2,) else 1
            request = echo(index)
            check(request, expected, lambda b: len(b) == len(request) and b[20] == 0 and b[24:] == request[24:])
            print('Confirmed', group or 'reset', 'echo returned on path', expected, flush=True)
    finally:
        for lane, sock in channels.items():
            send(lane, b'bye')
            sock.close()


if __name__ == '__main__':
    main()
