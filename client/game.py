"""Unordered datagrams inside the existing authenticated UDP session."""
import asyncio
import ipaddress
import os
import secrets
import socket
import struct
import time
from collections import OrderedDict

import full_transport as ft

# G, per-client random token, packet number, flow id, numeric UoT frame.
HEADER = struct.Struct('!c8sQI')
ECHO = ('192.0.2.1', 39101)
ENTRY_ECHO = ('192.0.2.1', 39102)


class Window:
    def __init__(self):
        self.top = self.bits = 0

    def accept(self, n):
        if not n or n <= self.top - 4096:
            return False
        if n > self.top:
            self.bits = (self.bits << min(n - self.top, 4096)) & ((1 << 4096) - 1)
            self.top = n
        mask = 1 << (self.top - n)
        if self.bits & mask:
            return False
        self.bits |= mask
        return True


def parse(packet):
    family = packet[21]
    if family not in (0, 1):
        raise ValueError()
    end = 26 if family == 0 else 38
    ip = ipaddress.ip_address(packet[22:end])
    port, size = struct.unpack_from('!HH', packet, end)
    if not port or port == 53 or len(packet) != end + 4 + size:
        raise ValueError()
    return ip, port, packet[end + 4:]


class Game:
    def __init__(self, dual, paths, bridge=False):
        self.dual, self.paths, self.bridge = dual, paths, bridge
        self.loop = asyncio.get_running_loop()
        self.routes = OrderedDict()
        self.windows = OrderedDict()
        self.peers = OrderedDict()
        self.window = Window()
        self.counter = 0
        self.local = None
        self.upstream = getattr(dual, 'upstream_socket', None)
        if bridge or self.upstream:
            self.local = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            self.local.setblocking(False)
            if bridge:
                self.path = os.environ['LINKFUSION_UPSTREAM_SOCKET'] + '.game'
                if os.path.exists(self.path):
                    os.unlink(self.path)
            else:
                self.path = self.upstream + '.' + secrets.token_hex(8)
            self.local.bind(self.path)
            self.loop.add_reader(self.local, self.read_local)
        self.timer = self.loop.call_later(15, self.expire)

    def expire(self):
        while self.peers and next(iter(self.peers.values()))[1] < time.monotonic() - 90:
            self.drop()
        self.timer = self.loop.call_later(15, self.expire)

    def drop(self):
        sock, _ = self.peers.popitem(last=False)[1]
        self.loop.remove_reader(sock)
        sock.close()

    def close(self):
        self.timer.cancel()
        while self.peers:
            self.drop()
        if self.local:
            self.loop.remove_reader(self.local)
            self.local.close()
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass

    def fanout(self, packet):
        for lane in self.paths:
            if lane.addr:
                lane.transmit(packet)

    def read_local(self):
        try:
            data, addr = self.local.recvfrom(1451)
            if not 30 <= len(data) <= 1450 or data[:1] != b'G':
                return
            if self.bridge:
                token = data[1:9]
                self.routes[token] = addr
                self.routes.move_to_end(token)
                if len(self.routes) > 256:
                    self.routes.popitem(last=False)
                self.duplicate(data)
            elif addr == self.upstream + '.game':
                self.fanout(data)
        except OSError:
            pass

    def incoming(self, packet):
        if not 30 <= len(packet) <= 1450:
            return
        try:
            _, token, number, flow = HEADER.unpack_from(packet)
            if not self.upstream:
                if token not in self.windows:
                    if len(self.windows) >= 256:
                        self.windows.popitem(last=False)
                    self.windows[token] = Window()
                self.windows.move_to_end(token)
                if not self.windows[token].accept(number):
                    return
            if self.bridge:
                addr = self.routes.get(token)
                if addr:
                    self.local.sendto(packet, addr)
                return
            if self.upstream and not self.window.accept(number):
                return
            ip, port, payload = parse(packet)
            if self.upstream and (str(ip), port) == ENTRY_ECHO:
                self.reply(token, flow, ip, port, payload)
                return
            echo = (str(ip), port) == ECHO
            if not echo and not ft.public(ip, self.dual.excluded):
                return
            if self.upstream:
                policy = self.dual.direct_routes
                policy.refresh()
                if echo or not policy(ip):
                    self.local.sendto(packet, self.upstream + '.game')
                    return
            if echo:
                self.reply(token, flow, ip, port, payload)
                return
            key = token, flow, ip, port
            if key not in self.peers:
                if len(self.peers) >= 256:
                    self.drop()
                sock = socket.socket(socket.AF_INET if ip.version == 4 else socket.AF_INET6, socket.SOCK_DGRAM)
                try:
                    sock.setblocking(False)
                    sock.connect((str(ip), port))
                    self.loop.add_reader(sock, self.receive, key, sock)
                except OSError:
                    sock.close()
                    return
            else:
                sock = self.peers[key][0]
            self.peers[key] = sock, time.monotonic()
            self.peers.move_to_end(key)
            sock.send(payload)
        except (ValueError, struct.error, OSError):
            return

    def receive(self, key, sock):
        try:
            data = sock.recv(1401)
            if len(data) <= 1400:
                self.reply(*key, data)
        except OSError:
            pass

    def duplicate(self, packet):
        # Fixed second copy, independent of delivery or ACK. Each gets a new nonce.
        self.paths[0].transmit(packet)
        self.loop.call_later(0.021, self.paths[0].transmit, packet)
        if len(packet) <= 512:
            self.loop.call_later(0.043, self.paths[0].transmit, packet)

    def reply(self, token, flow, ip, port, data):
        self.counter += 1
        # Separate number spaces for replies originating on Joker and Blue.
        n = self.counter * 2 + int(bool(self.upstream))
        send = self.fanout if self.upstream or len(self.paths)>1 else self.duplicate
        send(HEADER.pack(b'G', token, n, flow) +
                    bytes([int(ip.version == 6)]) + ip.packed + struct.pack('!H', port) +
                    struct.pack('!H', len(data)) + data)


def start(dual, paths, server):
    if (server and dual.extended and (getattr(dual, 'upstream_socket', None)
                                     or os.getenv('LINKFUSION_GAME') == '1')):
        return Game(dual, paths)
    if not server and os.getenv('LINKFUSION_UPSTREAM_SOCKET'):
        return Game(dual, paths, True)
