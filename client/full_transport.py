"""SOCKS5 CONNECT and sing-box UDP-over-TCP v2 for a multiplexed relay stream."""
import asyncio
import ipaddress
import json
import socket
import struct
import subprocess

UOT = 'sp.v2.udp-over-tcp.arpa'
OK = b'\x05\x00\x00\x01' + bytes(6)
ERROR = b'\x05\x05\x00\x01' + bytes(6)


def local_addresses():
    result = subprocess.check_output(['/usr/sbin/ip', '-j', 'address', 'show'], timeout=4)
    return {entry['local'] for device in json.loads(result) for entry in device['addr_info']}


def public(ip, excluded):
    address = ipaddress.ip_address(ip)
    if address.version == 6:
        if address.ipv4_mapped:
            return False
        if address not in ipaddress.ip_network('2000::/3') or address.sixtofour or address.teredo:
            return False
    return (address.is_global and not address.is_multicast and not address.is_reserved
            and not address.is_loopback and str(address) not in excluded)


async def address(reader, packet=False):
    kind = (await reader.readexactly(1))[0]
    if packet:
        kind = {0: 1, 1: 4, 2: 3}.get(kind)
    if kind in (1, 4):
        host = str(ipaddress.ip_address(await reader.readexactly(4 if kind == 1 else 16)))
    elif kind == 3:
        length = (await reader.readexactly(1))[0]
        host = (await reader.readexactly(length)).decode('ascii')
        if not host or not host.replace('.', '').replace('-', '').isalnum():
            raise ValueError('Invalid host')
    else:
        raise ValueError('Invalid address family')
    return host, int.from_bytes(await reader.readexactly(2), 'big')


async def socks_connect(reader, writer):
    count = (await reader.readexactly(1))[0]
    if 0 not in await reader.readexactly(count):
        raise ValueError('No supported SOCKS method')
    writer.write(b'\x05\x00')
    if await reader.readexactly(3) != b'\x05\x01\x00':
        raise ValueError('Expected SOCKS CONNECT')
    host, port = await address(reader)
    return f'{host}:{port}'.encode('ascii')


async def destination(host, port, kind, excluded):
    if not 1 <= port <= 65535 or '%' in host:
        raise ValueError('Invalid destination')
    try:
        ip = str(ipaddress.ip_address(host))
    except ValueError:
        results = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            host, port, type=kind), 6)
        ip = min(results, key=lambda row: row[0] != socket.AF_INET)[4][0]
    if not public(ip, excluded):
        raise ValueError('Denied destination')
    return ip, port


def encode_peer(host, port, packet=False):
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        raw = host.encode('ascii')
        return bytes([2 if packet else 3, len(raw)]) + raw + struct.pack('!H', port)
    kind = (0 if ip.version == 4 else 1) if packet else (1 if ip.version == 4 else 4)
    return bytes([kind]) + ip.packed + struct.pack('!H', port)


class DatagramStream:
    """One bounded association. Connected UDP sockets admit only the requested peers."""
    def __init__(self):
        self.reader = asyncio.StreamReader()
        self.closed = False
        self.sockets = {}

    def write(self, data):
        if self.closed:
            raise ConnectionError()
        self.reader.feed_data(data)
        if len(self.reader._buffer) > 1024 * 1024:
            self.close()
            raise BufferError()

    async def drain(self):
        pass

    def close(self):
        if not self.closed:
            self.closed = True
            self.reader.feed_eof()

    async def receive(self, sock, prefix, send):
        loop = asyncio.get_running_loop()
        while True:
            data = await loop.sock_recv(sock, 65535)
            frame = prefix + struct.pack('!H', len(data)) + data
            await send(frame)

    async def forward_replies(self, reader, send, connected, excluded):
        while True:
            prefix = b''
            if not connected:
                host, port = await address(reader, packet=True)
                if not public(host, excluded):
                    raise ValueError('Denied reply address')
                prefix = encode_peer(host, port, packet=True)
            size = await reader.readexactly(2)
            data = await reader.readexactly(int.from_bytes(size, 'big'))
            await send(prefix + size + data)

    async def serve(self, send, excluded, upstream=None, direct=None):
        loop = asyncio.get_running_loop()
        remote = receiver = None
        forwarded = set()
        pending = set()

        async def resolve(policy, query, prefix):
            reply = await policy.answer(query, upstream)
            if reply:
                await send(prefix + struct.pack('!H', len(reply)) + reply)

        def completed(task):
            pending.discard(task)
            if not task.cancelled() and task.exception():
                self.close()
        try:
            connected = (await self.reader.readexactly(1))[0]
            if connected not in (0, 1):
                raise ValueError('Invalid UDP association')
            target = await address(self.reader)
            while not self.closed:
                async with asyncio.timeout(120):
                    peer = target if connected else await address(self.reader, packet=True)
                    length = int.from_bytes(await self.reader.readexactly(2), 'big')
                    data = await self.reader.readexactly(length)
                if upstream and direct is not None and peer == ('1.1.1.1', 53):
                    direct.refresh()
                    policy = getattr(direct, 'split_dns', None)
                    if policy is not None:
                        if len(pending) >= 16:
                            await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                        prefix = b'' if connected else encode_peer(*peer, packet=True)
                        task = asyncio.create_task(resolve(policy, data, prefix))
                        pending.add(task)
                        task.add_done_callback(completed)
                        continue
                if upstream and peer not in self.sockets:
                    host, port = peer
                    if not 1 <= port <= 65535:
                        raise ValueError('Invalid UDP port')
                    try:
                        ip = ipaddress.ip_address(host)
                    except ValueError:
                        ip = None  # Domain-form datagrams are resolved at the exit.
                    if ip is not None and not public(host, excluded):
                        raise ValueError('Denied UDP address')
                    if peer not in forwarded:
                        if len(forwarded) + len(self.sockets) >= 32:
                            raise ValueError('Too many destinations')
                        if direct is not None:
                            direct.refresh()
                        if ip is None or direct is None or not direct(ip):
                            forwarded.add(peer)
                    if peer in forwarded:
                        if remote is None:
                            reader, remote = await asyncio.wait_for(upstream(), 12)
                            remote.write(bytes([connected]) + encode_peer(*target))
                            receiver = asyncio.create_task(self.forward_replies(
                                reader, send, connected, excluded))
                            receiver.add_done_callback(lambda _: self.close())
                        if receiver.done():
                            receiver.result()
                        prefix = b'' if connected else encode_peer(*peer, packet=True)
                        remote.write(prefix + struct.pack('!H', length) + data)
                        await asyncio.wait_for(remote.drain(), 12)
                        continue
                if peer not in self.sockets:
                    if len(self.sockets) >= 32:
                        raise ValueError('Too many destinations')
                    ip, port = await destination(*peer, socket.SOCK_DGRAM, excluded)
                    addr = ipaddress.ip_address(ip)
                    sock = socket.socket(socket.AF_INET6 if addr.version == 6 else socket.AF_INET,
                                         socket.SOCK_DGRAM)
                    sock.setblocking(False)
                    try:
                        sock.connect((ip, port))
                    except BaseException:
                        sock.close()
                        raise
                    prefix = b'' if connected else (bytes([int(addr.version == 6)]) +
                                                     addr.packed + struct.pack('!H', port))
                    task = asyncio.create_task(self.receive(sock, prefix, send))
                    self.sockets[peer] = sock, task
                sock, task = self.sockets[peer]
                if task.done():
                    task.result()
                await loop.sock_sendall(sock, data)
        finally:
            self.close()
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if remote is not None:
                remote.close()
            if receiver is not None:
                receiver.cancel()
                await asyncio.gather(receiver, return_exceptions=True)
            for sock, task in self.sockets.values():
                task.cancel()
                sock.close()
            await asyncio.gather(*(task for _, task in self.sockets.values()), return_exceptions=True)


def probe_udp(port=18765, timeout=5, domestic=False):
    """Check UDP DNS through the exact local SOCKS/UoT route before changing Windows."""
    import os
    nonce = os.urandom(2)
    query = nonce + bytes.fromhex('01000001000000000000') + b'\x07example\x03com\x00\x00\x01\x00\x01'
    if domestic:
        query = query[:12] + b'\x03www\x06aparat\x03com\x00\x00\x01\x00\x01'
    with socket.create_connection(('127.0.0.1', port), timeout) as sock:
        with sock.makefile('rb') as reply:
            sock.sendall(b'\x05\x01\x00')
            if reply.read(2) != b'\x05\x00':
                return False
            sock.sendall(b'\x05\x01\x00\x03' + bytes([len(UOT)]) + UOT.encode() + b'\x00\x00')
            header = reply.read(4)
            if header[:3] != b'\x05\x00\x00':
                return False
            length = {1: 4, 4: 16}.get(header[3])
            if not length:
                return False
            reply.read(length+2)
            sock.sendall(b'\x01\x01\x01\x01\x01\x01\x00\x35' + struct.pack('!H', len(query)) + query)
            data = reply.read(int.from_bytes(reply.read(2), 'big'))
            return len(data) >= 12 and data[:2] == nonce and bool(data[2] & 128) and data[3] & 15 == 0
