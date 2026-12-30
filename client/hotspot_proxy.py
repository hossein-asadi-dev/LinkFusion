"""Opt-in HTTP and HTTPS for one associated hotspot device, through the local relay."""
import asyncio
import ipaddress
import re
import socket
import threading
import time


BUSY = b'HTTP/1.1 503 Service Unavailable\r\nRetry-After: 1\r\nConnection: close\r\n\r\n'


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


def connect_header(host, port):
    host = host.lower()
    if len(host) > 253 or not re.fullmatch(rb'(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z0-9-]{1,63}', host):
        raise ValueError('Invalid host')
    if host.endswith((b'.arpa', b'.local', b'.localhost')):
        raise ValueError('Local destinations are unavailable')
    if host.rsplit(b'.', 1)[-1].isdigit():
        address = ipaddress.IPv4Address(host.decode('ascii'))
        if not address.is_global or address.is_multicast:
            raise ValueError('Public addresses only')
    target = host + b':' + port
    return b'CONNECT '+target+b' HTTP/1.1\r\nHost: '+target+b'\r\n\r\n'


def request(header):
    """Return the relay handshake and, for plain HTTP, one origin-form request."""
    first, *fields = header[:-4].split(b'\r\n')
    match = re.fullmatch(rb'CONNECT ([A-Za-z0-9.-]{1,253}):443 HTTP/1\.[01]', first)
    if match:
        return connect_header(match[1], b'443'), None

    # Android connectivity checks use absolute-form HTTP GET as well as HTTPS.
    # Do not synthesize a probe response or replay the client's proxy headers.
    match = re.fullmatch(rb'(GET|HEAD) (?i:http)://([A-Za-z0-9.-]{1,253})(?::80)?'
                         rb'([/?][\x21-\x7e]*)? HTTP/1\.[01]', first)
    if not match:
        raise ValueError('Unsupported request')
    method, host, path = match.groups()
    path = path or b'/'
    if path.startswith(b'?'):
        path = b'/'+path
    if b'#' in path or b'\\' in path:
        raise ValueError('Invalid request target')
    hello = connect_header(host, b'80')
    blocked = {b'host', b'connection', b'keep-alive', b'te', b'trailer', b'upgrade',
               b'proxy-authorization', b'proxy-connection', b'proxy-authenticate'}
    headers = []
    for field in fields:
        name, sep, value = field.partition(b':')
        if (not sep or not re.fullmatch(rb"[!#$%&'*+.^_`|~0-9a-zA-Z-]+", name)
                or re.search(rb'[\x00-\x08\x0a-\x1f\x7f]', value)):
            raise ValueError('Invalid HTTP field')
        key = name.lower()
        if key in (b'transfer-encoding', b'expect') or (key == b'content-length' and value.strip() != b'0'):
            raise ValueError('No HTTP request bodies')
        if key == b'connection':
            blocked.update(token.strip().lower() for token in value.split(b','))
        if key != b'content-length':
            headers.append((key, field))
    lines = [method+b' '+path+b' HTTP/1.1', b'Host: '+host, b'Connection: close']
    lines.extend(field for key, field in headers if key not in blocked)
    return hello, b'\r\n'.join(lines)+b'\r\n\r\n'


class Statistics:
    # Session counts only. No history of URLs, names or payloads.
    def __init__(self):
        self.https = self.answered = self.http = self.failed = 0
        self.down = self.up = 0
        self.busy = self.retried = 0
        self.trace = 'not requested'


class WebProxy:
    def __init__(self, gateway, peer, mac):
        if not pair(gateway, peer):
            raise ValueError('No hotspot IPv4 pair')
        self.gateway, self.peer, self.mac = gateway, peer, mac
        self.expires = time.monotonic()+10
        self.closed = threading.Event()
        self.connected = 0
        self.stats = Statistics()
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
        async with await asyncio.start_server(self.handle, sock=listener, limit=32768):
            while not self.closed.is_set() and time.monotonic() < self.expires:
                await asyncio.sleep(.2)
        # asyncio.run cancels this listener's remaining connections on exit.

    def local_page(self, header):
        # A local, explicit check of the device-to-PC hop, even for browsers
        # that bypass the proxy for local addresses. Never answer Internet probes.
        authority = f'{self.gateway}:{self.port}'.encode('ascii')
        line, *fields = header[:-4].split(b'\r\n')
        if [f.partition(b':')[2].strip() for f in fields if f.lower().startswith(b'host:')] != [authority]:
            return None
        if line in (b'GET /favicon.ico HTTP/1.1', b'GET http://'+authority+b'/favicon.ico HTTP/1.1'):
            return b'HTTP/1.1 404 Not Found\r\nConnection: close\r\nContent-Length: 0\r\n\r\n'
        if line not in (b'GET / HTTP/1.1', b'GET http://'+authority+b'/ HTTP/1.1'):
            return None
        body = (b'<!doctype html><meta name="viewport" content="width=device-width">'
                b'<title>LinkFusion</title><h2>LinkFusion hotspot reachable</h2>'
                b'<p>Your device reached this PC. Internet access still needs a separate check.</p>'
                b'<a rel="noreferrer" href="https://speed.cloudflare.com/cdn-cgi/trace">'
                b'Test internet access over HTTPS</a>')
        return (b'HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n'
                b'Cache-Control: no-store\r\nConnection: close\r\nContent-Length: '+
                str(len(body)).encode()+b'\r\n\r\n'+body)

    async def upload(self, reader, upstream):
        while chunk := await reader.read(32768):
            upstream.write(chunk)
            await upstream.drain()
            self.stats.up += len(chunk)

    async def download(self, relay, writer, https, trace):
        first = True
        while True:
            # An established tunnel can legitimately sit idle or only upload.
            read = relay.read(32768)
            chunk = await read if https else await asyncio.wait_for(read, 30)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
            self.stats.down += len(chunk)
            if first:
                if https:
                    self.stats.answered += 1
                else:
                    self.stats.http += 1
                if trace:
                    self.stats.trace = 'data returned'
                first = False
        if first:
            raise ConnectionError('No response from relay')

    async def handle(self, reader, writer):
        peer = writer.get_extra_info('peername')
        if (not peer or peer[0] != self.peer or self.closed.is_set()
                or time.monotonic() >= self.expires):
            writer.close()
            return
        if self.connected >= 32:
            self.stats.busy += 1
            writer.write(BUSY)
            writer.close()
            return
        self.connected += 1
        upstream = None
        tasks = []
        established = trace = False
        try:
            header = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 8)
            page = self.local_page(header)
            if page:
                writer.write(page)
                await writer.drain()
                return
            data, plain = request(header)
            trace = data.startswith(b'CONNECT speed.cloudflare.com:443 ')
            if trace:
                self.stats.trace = 'connecting'
            # Only retry a busy local relay before accepting the CONNECT or
            # forwarding any application data. Never replay a client request.
            for attempt in range(2):
                relay, upstream = await asyncio.wait_for(asyncio.open_connection('127.0.0.1', 18765), 4)
                upstream.write(data)
                await upstream.drain()
                response = await asyncio.wait_for(relay.readuntil(b'\r\n\r\n'), 20)
                if response.startswith((b'HTTP/1.1 200 ', b'HTTP/1.0 200 ')):
                    break
                if not response.startswith(b'HTTP/1.1 503 '):
                    if trace:
                        self.stats.trace = 'relay 502' if response.startswith(b'HTTP/1.1 502 ') else 'refused'
                    raise OSError('Relay refused connection')
                self.stats.busy += 1
                if attempt:
                    if trace:
                        self.stats.trace = 'relay busy'
                    writer.write(BUSY)
                    return
                upstream.close()
                await asyncio.sleep(1)
                if self.closed.is_set() or time.monotonic() >= self.expires or writer.is_closing():
                    return
                self.stats.retried += 1
            established = True
            if plain is not None:
                # The relay treats EOF as a full close. Keep the stream open
                # until the origin has sent its reply. Never forward a second request.
                upstream.write(plain)
                await upstream.drain()
                self.stats.up += len(plain)
                await self.download(relay, writer, False, False)
                return

            self.stats.https += 1
            if trace:
                self.stats.trace = 'waiting for data'
            writer.write(b'HTTP/1.1 200 Connection established\r\n\r\n')
            await writer.drain()
            send = asyncio.create_task(self.upload(reader, upstream))
            receive = asyncio.create_task(self.download(relay, writer, True, trace))
            tasks = [send, receive]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if receive in done:
                receive.result()
            else:
                # A client can finish writing before the response reaches it.
                send.result()
                await asyncio.wait_for(receive, 15)
        except (ValueError, EOFError, OSError, asyncio.LimitOverrunError, asyncio.TimeoutError):
            if trace and self.stats.trace in ('connecting', 'waiting for data'):
                self.stats.trace = 'no reply' if established else 'connect failed'
            self.stats.failed += 1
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
