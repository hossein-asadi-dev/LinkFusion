"""Per-question DNS policy for a chained entry's Full Tunnel resolver."""
import asyncio
import ipaddress
import re
import socket
import struct

import full_transport as ft


def question(data):
    if len(data) < 17 or data[4:6] != b'\0\1':
        raise ValueError('Expected one question')
    labels = []
    pos = 12
    while pos < len(data) and data[pos]:
        length = data[pos]
        pos += 1
        if length > 63 or pos + length >= len(data):
            raise ValueError('Invalid DNS label')
        labels.append(data[pos:pos+length].lower())
        pos += length
    if pos > 266 or pos+5 > len(data):
        raise ValueError('Invalid question')
    return tuple(labels), pos+5


class SplitDNS:
    def __init__(self, config):
        resolver = ipaddress.IPv4Address(config['resolver'])
        suffixes = config['suffixes']
        if not ft.public(str(resolver), set()) or not isinstance(suffixes, list) or not suffixes:
            raise ValueError('Invalid split DNS settings')
        self.resolver = str(resolver)
        self.suffixes = []
        for name in suffixes:
            if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*', name):
                raise ValueError('Invalid DNS suffix')
            self.suffixes.append(tuple(name.lower().encode('ascii').split(b'.')))
        self.slots = asyncio.Semaphore(32)

    def domestic(self, labels):
        return any(labels[-len(s):] == s for s in self.suffixes)

    async def local(self, data):
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.connect((self.resolver, 53))
            await loop.sock_sendall(sock, data)
            return await loop.sock_recv(sock, 65535)

    async def foreign(self, data, upstream):
        # A failed Blue stream must never close the shared client DNS association.
        reader, writer = await upstream()
        try:
            writer.write(b'\x01' + ft.encode_peer('1.1.1.1', 53) + struct.pack('!H', len(data)) + data)
            await writer.drain()
            return await reader.readexactly(int.from_bytes(await reader.readexactly(2), 'big'))
        finally:
            writer.close()

    async def answer(self, data, upstream):
        try:
            labels, end = question(data)
        except ValueError:
            return None
        if data[2] & 0xf8 or data[6:10] != bytes(4):
            return None
        try:
            async with asyncio.timeout(3), self.slots:
                reply = await (self.local(data) if self.domestic(labels) else self.foreign(data, upstream))
            if (reply[:2] != data[:2] or len(reply) < end or not reply[2] & 128
                    or question(reply) != (labels, end) or reply[end-4:end] != data[end-4:end]):
                raise ValueError('Mismatched DNS reply')
            return reply
        except (OSError, ValueError, asyncio.IncompleteReadError):
            # SERVFAIL, preserving the transaction and question only.
            return data[:2] + b'\x81\x82\0\1' + bytes(6) + data[12:end]
