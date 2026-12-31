"""Per-session Wi-Fi Direct accounting. Runs in a separate isolated worker."""
import ctypes as c
from contextlib import ExitStack
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import uuid


def mac(value):
    clean = value.replace('-', '').replace(':', '').lower()
    if re.fullmatch('[a-f0-9]{12}', clean):
        return bytes.fromhex(clean)
    return None


class Totals:
    """Only keep counters. Neither endpoints on the Internet nor packets are stored."""
    def __init__(self):
        self.by_mac = {}
        self.lock = threading.Lock()
        self.partial = False
        self.dhcp = [0, 0]

    def frame(self, header):
        # Ethernet on the private side of NAT. Ignore control and broadcast traffic.
        if len(header) < 20:
            return
        offset = 14
        if header[12:14] in (b'\x81\x00', b'\x88\xa8'):
            offset += 4
        if len(header) < offset+6:
            return
        proto = header[offset-2:offset]
        if proto == b'\x08\x00' and header[offset] >> 4 == 4:
            size = int.from_bytes(header[offset+2:offset+4], 'big')
            if size < 20:
                return
        elif proto == b'\x86\xdd' and header[offset] >> 4 == 6:
            size = 40 + int.from_bytes(header[offset+4:offset+6], 'big')
        else:
            return
        # Directional startup diagnostics. Only consult IPv4 header fields,
        # transport ports and TCP flags. Never retain addresses or packet data.
        events = (None, None)
        if (proto == b'\x08\x00' and len(header) >= offset+24
                and not (header[offset+6] & 31 or header[offset+7])):
            start = offset + 4*(header[offset] & 15)
            if start >= offset+20 and len(header) >= start+4:
                src = int.from_bytes(header[start:start+2], 'big')
                dst = int.from_bytes(header[start+2:start+4], 'big')
                if header[offset+9] == 17:
                    if (src, dst) in ((68, 67), (67, 68)):
                        with self.lock:
                            self.dhcp[int(src == 67)] += 1
                    events = (3 if src == 53 else None, 2 if dst == 53 else None)
                elif header[offset+9] == 6 and len(header) >= start+14:
                    flags = header[start+13] & 0x12
                    events = (5 if src == 443 and flags == 0x12 else None,
                              4 if dst == 443 and flags == 2 else None)
        if header[0] & 1:
            return
        with self.lock:
            for index, key in enumerate((header[:6], header[6:12])):
                if key in self.by_mac or len(self.by_mac) < 128:
                    counts = self.by_mac.setdefault(key, [0]*6)
                    counts[index] += size
                    if events[index] is not None:
                        counts[events[index]] += 1
                else:
                    self.partial = True

    def snapshot(self):
        with self.lock:
            return {key: tuple(value) for key, value in self.by_mac.items()}


# Windows Packet Monitor API v1. The session is private and limited to one
# network interface. Never use global pktmon start/stop or change its filters.
P, U32, U16 = c.c_void_p, c.c_uint32, c.c_uint16


class Source(c.Structure):
    _fields_ = [('kind', U32), ('name', U16*64), ('description', U16*128),
                ('id', U32), ('secondary', U32), ('parent', U32), ('present', U32),
                ('detail', c.c_uint64*2)]


class Descriptor(c.Structure):
    _fields_ = [('data', P), ('size', U32), ('metadata', U32), ('offset', U32),
                ('length', U32), ('missed_write', U32), ('missed_read', U32)]


Callback = getattr(c, 'WINFUNCTYPE', c.CFUNCTYPE)(None, P, c.POINTER(Descriptor))


class Stream(c.Structure):
    _fields_ = [('context', P), ('event', P), ('callback', Callback),
                ('multiplier', U16), ('truncate', U16)]


def lookup(api, handle, guid, address):
    size = c.c_size_t()
    enum = api.PacketMonitorEnumDataSources
    enum(handle, 1, 1, c.c_size_t(0), c.byref(size), None)
    if not 8 <= size.value <= 16*1024*1024:
        raise OSError('No adapter list')
    buf = c.create_string_buffer(size.value)
    if enum(handle, 1, 1, c.c_size_t(len(buf)), c.byref(size), buf):
        raise OSError('Adapter list unavailable')
    base = c.addressof(buf)
    count = U32.from_buffer(buf).value
    if count > (len(buf)-8)//8:
        raise ValueError('Invalid adapter count')
    candidates = []
    for pos in range(count):
        ptr = P.from_buffer(buf, 8+pos*8).value
        if not ptr or not base <= ptr <= base+len(buf)-c.sizeof(Source):
            continue
        item = Source.from_address(ptr)
        if item.kind != 1:
            continue
        raw = bytes(item.detail)
        if item.present & 1:
            if raw == guid.bytes_le:
                return Source.from_buffer_copy(item)
        elif address and item.present & 8 and raw[:6] == address:
            candidates.append(item)
    if len(candidates) != 1:
        raise OSError('Wi-Fi Direct source unavailable')
    # Preserve the returned record, including the driver-specific ID.
    return Source.from_buffer_copy(candidates[0])


def start_stream(stack, guid, address, totals):
    api = c.WinDLL(str(Path(os.environ['SystemRoot'])/'System32/pktmonapi.dll'))

    def check(code):
        if code:
            raise OSError('Packet Monitor unavailable')

    @Callback
    def on_frame(_, pointer):
        d = pointer.contents
        if d.missed_write or d.missed_read:
            totals.partial = True
        if d.data and d.offset <= d.size and min(d.length, d.size-d.offset) >= 20:
            totals.frame(c.string_at(d.data+d.offset, min(52, d.length, d.size-d.offset)))

    handle, session, stream = P(), P(), P()
    check(api.PacketMonitorInitialize(0x10000, None, c.byref(handle)))
    stack.callback(api.PacketMonitorUninitialize, handle)
    source = lookup(api, handle, guid, address)
    cfg = Stream(None, None, on_frame, 4, 52)
    stack.callback(lambda: cfg)  # Keep the callback alive until after stream closure.
    check(api.PacketMonitorCreateRealtimeStream(handle, c.byref(cfg), c.byref(stream)))
    stack.callback(api.PacketMonitorCloseRealtimeStream, stream)
    label = c.c_wchar_p('LinkFusion-'+uuid.uuid4().hex)
    check(api.PacketMonitorCreateLiveSession(handle, label, c.byref(session)))
    stack.callback(api.PacketMonitorCloseSessionHandle, session)
    check(api.PacketMonitorAddSingleDataSourceToSession(session, c.byref(source)))
    check(api.PacketMonitorAttachOutputToSession(session, stream))
    check(api.PacketMonitorSetSessionActive(session, 1))
    stack.callback(api.PacketMonitorSetSessionActive, session, 0)


class DeviceMeter:
    def __init__(self):
        self.previous = {}
        self.last = None
        self.last_clients = set()
        self.estimated = {}

    def sample(self, message, counters, now, partial=False):
        clients = {}
        for item in message['clients'][:32]:
            key = mac(item['mac'])
            if key:
                clients[key] = item
        stats = message['sent'], message['received']
        # A single stable client can use the adapter delta as an explicit
        # estimate. Never divide aggregate traffic among multiple clients.
        if self.last and len(clients) == message['count'] == 1 and self.last_clients == clients.keys():
            key = next(iter(clients))
            values = self.estimated.setdefault(key, [0, 0])
            for i in range(2):
                values[i] += max(0, stats[i]-self.last[i])
        self.last = stats
        self.last_clients = set(clients) if len(clients) == message['count'] else set()
        rows = []
        sources = set()
        for key, item in clients.items():
            name = ''.join(ch for ch in item.get('name', '') if ch.isprintable())[:48]
            try:
                ip = str(ipaddress.ip_address(item.get('ip', '')))
            except ValueError:
                ip = ''
            row = dict(mac=key.hex(':'), name=name, ip=ip)
            source, values = 'meter', counters.get(key)
            if values is None:
                source, values = 'estimate', self.estimated.get(key) if len(clients) == message['count'] == 1 else None
            if values is not None:
                if len(values) == 6:
                    row['probes'] = values[2:]
                down, up = values[:2]
                prior = self.previous.get(key)
                speed = [None, None]
                if prior and prior[0] == source and now > prior[1]:
                    speed = [max(0, value-old)*8e-6/(now-prior[1])
                             for value, old in zip((down, up), prior[2:])]
                self.previous[key] = source, now, down, up
                row.update(down=down, up=up, rx=speed[0], tx=speed[1], estimate=source == 'estimate')
                sources.add(source)
            else:
                self.previous.pop(key, None)
                sources.add('unknown')
            rows.append(row)
        self.previous = {k: v for k, v in self.previous.items() if k in clients}
        return dict(rows=rows, gateway=message.get('gateway', ''), partial=partial,
                    missing=len(rows) != message['count'] or 'unknown' in sources,
                    estimated='estimate' in sources)


def run():
    totals, meter, device = Totals(), DeviceMeter(), None
    with ExitStack() as stack:
        for line in sys.stdin.buffer:
            msg = json.loads(line)
            if device is None:
                device = msg['adapter']
                try:
                    start_stream(stack, uuid.UUID(device), mac(msg['hardware']), totals)
                    monitoring = True
                except (OSError, ValueError, AttributeError):
                    monitoring = False
                    stack.close()
            if device != msg['adapter']:
                return
            result = meter.sample(msg, totals.snapshot(), time.monotonic(), totals.partial)
            if monitoring:
                with totals.lock:
                    result['dhcp'] = totals.dhcp.copy()
            print(json.dumps(result, separators=(',', ':'), allow_nan=False), flush=True)


if __name__ == '__main__':
    run()
