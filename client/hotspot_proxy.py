"""Opt-in HTTPS CONNECT for one associated hotspot device, through the local relay."""
import asyncio
import ipaddress
import re
import socket
import threading
import time


def pair(gateway, client):
    try:
        local, peer = map(ipaddress.IPv4Address, (gateway, client))
    except ValueError:
        return None
    subnet = ipaddress.ip_network(f'{local}/24', strict=False)
    if not any(subnet.subnet_of(ipaddress.ip_network(net)) for net in
               ('192.168.0.0/16', '172.16.0.0/12', '10.0.0.0/8')):
        return None
    if local == peer or peer not in subnet or any(ip in (subnet.network_address, subnet.broadcast_address)
                                                  for ip in (local, peer)):
        return None
    return str(local), str(peer)


def request(header):
    # Rebuild a minimal request. Never pass on proxy credentials, extra headers,
    # arbitrary methods, ports or the local relay's management protocol.
    match = re.fullmatch(rb'CONNECT ([A-Za-z0-9.-]{1,253}):443 HTTP/1\.[01]', header.split(b'\r\n', 1)[0])
    if not match:
        raise ValueError('Only HTTPS CONNECT is supported')
    host = match[1].lower()
    if not re.fullmatch(rb'(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z0-9-]{1,63}', host):
        raise ValueError('Invalid host')
    if host.endswith((b'.arpa', b'.local', b'.localhost')):
        raise ValueError('Local destinations are unavailable')
    if host.rsplit(b'.', 1)[-1].isdigit():
        address = ipaddress.IPv4Address(host.decode('ascii'))
        if not address.is_global or address.is_multicast:
            raise ValueError('Public addresses only')
    return b'CONNECT '+host+b':443 HTTP/1.1\r\nHost: '+host+b':443\r\n\r\n'


async def copy_stream(reader, writer):
    while chunk := await reader.read(32768):
        writer.write(chunk)
        await writer.drain()


class WebProxy:
    def __init__(self, gateway, peer, mac):
        if not pair(gateway, peer):
            raise ValueError('No hotspot IPv4 pair')
        self.gateway, self.peer, self.mac = gateway, peer, mac
        self.expires = time.monotonic()+10
        self.closed = threading.Event()
        self.connected = 0
        self.requests = 0
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind((gateway, 0))
            self.port = listener.getsockname()[1]
            listener.setblocking(False)
            threading.Thread(target=self.run, args=(listener,), daemon=True).start()
        except BaseException:
            listener.close()
            raise

    def refresh(self, report):
        if report.get('gateway') != self.gateway or not any(
                row['mac'] == self.mac and row.get('ip') == self.peer for row in report.get('rows', [])):
            self.close()
        if not self.closed.is_set():
            self.expires = time.monotonic()+10
            return True
        return False

    def close(self):
        self.closed.set()

    def run(self, listener):
        with listener:
            try:
                asyncio.run(self.serve(listener))
            except OSError:
                pass
            finally:
                self.close()

    async def serve(self, listener):
        async with await asyncio.start_server(self.handle, sock=listener, limit=8192):
            while not self.closed.is_set() and time.monotonic() < self.expires:
                await asyncio.sleep(.2)
        # asyncio.run cancels this listener's remaining connections on exit.

    async def handle(self, reader, writer):
        if (writer.get_extra_info('peername')[0] != self.peer or self.closed.is_set()
                or time.monotonic() >= self.expires or self.connected >= 32):
            writer.close()
            return
        self.connected += 1
        upstream = None
        tasks = []
        established = False
        try:
            header = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 8)
            data = request(header)
            relay, upstream = await asyncio.wait_for(asyncio.open_connection('127.0.0.1', 18765), 4)
            upstream.write(data)
            response = await asyncio.wait_for(relay.readuntil(b'\r\n\r\n'), 20)
            if not response.startswith((b'HTTP/1.1 200 ', b'HTTP/1.0 200 ')):
                raise OSError('Relay refused connection')
            established = True
            self.requests += 1
            writer.write(b'HTTP/1.1 200 Connection established\r\n\r\n')
            tasks = [asyncio.create_task(copy_stream(reader, upstream)),
                     asyncio.create_task(copy_stream(relay, writer))]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (ValueError, EOFError, OSError, asyncio.LimitOverrunError, asyncio.TimeoutError):
            if not established:
                writer.write(b'HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n')
        finally:
            self.connected -= 1
            writer.close()
            if upstream:
                upstream.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
