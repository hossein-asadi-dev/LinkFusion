"""Synthetic frames, control snapshots and local-only HTTPS fallback."""
import asyncio
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'client'))
import hotspot_meter as meter
import hotspot_proxy as web
import LinkFusionTun as helper
from hotspot import device_values

AP, A, B = (bytes.fromhex(f'0200000000{i:02x}') for i in range(3))


def sample(keys, sent=0, received=0):
    return dict(count=len(keys), sent=sent, received=received, gateway='192.168.137.1',
                clients=[dict(name='Guest\n', mac=key.hex('-'), ip=f'192.168.137.{key[-1]+1}')
                         for key in keys])


class MeterTests(unittest.TestCase):
    def test_ip_lengths_direction_reordering_and_rates(self):
        totals = meter.Totals()
        dev = meter.DeviceMeter()
        v4 = b'\x08\x00\x45\x00\x05\xdc'+bytes(6)
        tagged6 = b'\x81\x00\x00\x00\x86\xdd'+bytes.fromhex('600000000064')
        totals.frame(A+AP+v4)
        totals.frame(AP+B+tagged6)
        totals.frame(b'\xff'*6+B+v4)
        totals.frame(A+AP+b'\x08\x06'+bytes(10))
        totals.frame(A+AP+tagged6[:8])
        rows = dev.sample(sample([A, B]), totals.snapshot(), 1)['rows']
        self.assertEqual([(r['down'], r['up'], r['rx']) for r in rows], [(1500, 0, None), (0, 140, None)])
        totals.frame(AP+A+v4)
        totals.frame(B+AP+v4)
        report = dev.sample(sample([B, A]), totals.snapshot(), 3, True)
        b, a = report['rows']
        self.assertEqual(a['name'], 'Guest')
        self.assertAlmostEqual(a['tx'], .006)
        self.assertAlmostEqual(b['rx'], .006)
        self.assertEqual(device_values(b)[2:], ('<0.01', '0.00', '1.50 KB', '140 B', '1.64 KB'))
        self.assertTrue(report['partial'])
        self.assertFalse(report['estimated'])
        dev.sample(sample([B]), totals.snapshot(), 4)
        row = dev.sample(sample([A]), totals.snapshot(), 6)['rows'][0]
        self.assertEqual(row['down'], 1500)
        self.assertIsNone(row['tx'])

    def test_client_dns_and_tcp_handshakes(self):
        totals = meter.Totals()
        for src, dst, kind, port, flags in ((A, AP, 17, 53, 0), (AP, A, 17, 53, 0),
                                            (A, AP, 6, 443, 2), (AP, A, 6, 443, 18),
                                            (A, AP, 6, 443, 16)):
            header = b'\x08\x00\x45\x00\x00\x3c'+bytes(5)+bytes([kind])+bytes(10)
            ports = (port, 5000) if dst == A else (5000, port)
            tcp = b''.join(p.to_bytes(2, 'big') for p in ports)+bytes(9)+bytes([flags])
            totals.frame(dst+src+header+tcp)
        row = meter.DeviceMeter().sample(sample([A]), totals.snapshot(), 1)['rows'][0]
        self.assertEqual(row['probes'], (1, 1, 1, 1))

    def test_estimate_only_after_stable_single_client(self):
        dev = meter.DeviceMeter()
        self.assertTrue(dev.sample(sample([A], 100), {}, 0)['missing'])
        result = dev.sample(sample([A], 500, 300), {}, 1)
        self.assertTrue(result['estimated'])
        self.assertEqual(result['rows'][0]['down'], 400)
        self.assertEqual(result['rows'][0]['up'], 300)
        mixed = dev.sample(sample([A, B], 600), {}, 2)
        self.assertTrue(mixed['missing'])
        self.assertFalse(mixed['estimated'])
        self.assertTrue(all('down' not in row for row in mixed['rows']))
        dev.sample(sample([B], 900), {}, 3)
        row = dev.sample(sample([B], 1000), {}, 4)['rows'][0]
        self.assertEqual(row['down'], 100)
        changed = sample([B], 9999)
        changed['count'] = 2
        self.assertNotIn('down', dev.sample(changed, {}, 5)['rows'][0])

    def test_no_old_samples_on_stop_or_timeout(self):
        worker = helper.Hotspot.__new__(helper.Hotspot)
        worker.closing = False
        worker.state = b'1'
        worker.snapshot = time.monotonic(), b'{}'
        self.assertEqual(worker.report(), b'\x00\x02{}')
        worker.closing = True
        self.assertEqual(worker.report(), bytes(2))
        worker.closing = False
        worker.snapshot = time.monotonic()-10, b'{}'
        self.assertEqual(worker.report(), bytes(2))
        worker.measure(b'!')
        self.assertEqual(worker.report(), bytes(2))


class ProxyTests(unittest.IsolatedAsyncioTestCase):
    def test_scope_and_headers(self):
        self.assertTrue(web.pair('192.168.137.1', '192.168.137.7'))
        for gateway, client in [('127.0.0.1', '127.0.0.2'), ('192.168.1.1', '192.168.2.1'),
                                ('10.0.0.1', '10.0.0.1'), ('10.0.0.1', '10.0.0.255'),
                                ('0.0.0.0', '1.2.3.4'), (None, None)]:
            self.assertIsNone(web.pair(gateway, client))
        for host in (b'localhost:443', b'127.0.0.1:443', b'10.0.0.1:443', b'example.com:22',
                     b'sp.v2.udp-over-tcp.arpa:443', b'user@example.com:443'):
            with self.assertRaises(ValueError):
                web.request(b'CONNECT '+host+b' HTTP/1.1\r\n\r\n')

    async def test_listener_lifetime_on_loopback(self):
        # Only substitute the private address check. Use real listener startup,
        # request rejection and automatic shutdown when the association disappears.
        with patch.object(web, 'pair', return_value=True):
            service = web.WebProxy('127.0.0.1', '127.0.0.1', A.hex(':'))
        try:
            for _ in range(20):
                try:
                    reader, writer = await asyncio.open_connection(service.gateway, service.port)
                    break
                except ConnectionRefusedError:
                    await asyncio.sleep(.05)
            else:
                self.fail('Proxy did not start')
            writer.write(b'CONNECT example.com:22 HTTP/1.1\r\n\r\n')
            self.assertIn(b'502', await asyncio.wait_for(reader.read(), 3))
            writer.close()
            await writer.wait_closed()
            self.assertFalse(service.refresh(dict(gateway=service.gateway, rows=[])))
            await asyncio.sleep(.5)
            with self.assertRaises(OSError):
                await asyncio.open_connection(service.gateway, service.port)
        finally:
            service.close()

    async def test_forward_and_revoke(self):
        proxy = web.WebProxy.__new__(web.WebProxy)
        proxy.closed = threading.Event()
        proxy.peer, proxy.gateway, proxy.mac = '127.0.0.1', '192.168.137.1', A.hex(':')
        proxy.connected = proxy.requests = 0
        self.assertTrue(proxy.refresh(dict(gateway=proxy.gateway, rows=[dict(ip=proxy.peer, mac=proxy.mac)])))
        seen = []

        async def relay(reader, writer):
            seen.append(await reader.readuntil(b'\r\n\r\n'))
            writer.write(b'HTTP/1.1 200 OK\r\n\r\n')
            writer.write(await reader.readexactly(4))
            await writer.drain()
            writer.close()

        connect = asyncio.open_connection
        async with await asyncio.start_server(relay, '127.0.0.1', 0) as remote, \
                   await asyncio.start_server(proxy.handle, '127.0.0.1', 0) as server:
            async def local(host, port):
                self.assertEqual((host, port), ('127.0.0.1', 18765))
                return await connect(*remote.sockets[0].getsockname())
            with patch.object(asyncio, 'open_connection', local):
                reader, writer = await connect(*server.sockets[0].getsockname())
                writer.write(b'CONNECT example.com:443 HTTP/1.1\r\nProxy-Authorization: secret\r\n\r\nDATA')
                data = await asyncio.wait_for(reader.read(), 3)
                self.assertTrue(data.endswith(b'\r\n\r\nDATA'))
                self.assertNotIn(b'secret', seen[0])
                self.assertEqual(proxy.requests, 1)
                writer.close()
                self.assertFalse(proxy.refresh(dict(gateway=proxy.gateway, rows=[])))
                self.assertTrue(proxy.closed.is_set())
