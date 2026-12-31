import asyncio
import json
import ipaddress
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'client'))
sys.path.insert(0, str(ROOT / 'server'))
import chain
import dual


class RouteTests(unittest.TestCase):
    def test_reload_and_boundaries(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'entry.json'
            source = path.with_name('routes.txt')
            path.write_text(json.dumps(dict(direct_routes=['8.8.8.8'], direct_routes_file=source.name)))
            source.write_text('1.1.1.0/24 # example\n')
            rules = chain.DirectRoutes(path)
            rules.refresh()
            for value in ('1.1.1.0', '1.1.1.255', '8.8.8.8'):
                self.assertTrue(rules(ipaddress.ip_address(value)))
            self.assertFalse(rules(ipaddress.ip_address('1.1.2.0')))
            source.write_text('9.9.9.9')
            rules.refresh()
            self.assertFalse(rules(ipaddress.ip_address('1.1.1.1')))
            self.assertTrue(rules(ipaddress.ip_address('9.9.9.9')))
            for bad in ('0.0.0.0/0', '::1', '1.1.1.2/24'):
                source.write_text(bad)
                with self.assertRaises(ValueError):
                    rules.refresh()

    def test_iran_snapshot(self):
        rules = chain.DirectRoutes(ROOT / 'server/iran-ipv4.txt')
        items = [ipaddress.ip_network(x) for x in rules.path.read_text().splitlines() if not x.startswith('#')]
        self.assertTrue(any(ipaddress.ip_address('185.147.179.11') in n for n in items))
        self.assertFalse(any(ipaddress.ip_address('1.1.1.1') in n for n in items))

    def test_strict_route(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = dict(profile='blue', protocol='udp', fallback_direct=False, udp_port=42003)
            path = root / 'joker-blue.json'
            path.write_text(json.dumps(config))
            self.assertEqual(chain.route('joker-blue', root),
                             (root / 'profiles/blue.json', '/run/lf-joker-blue/blue.sock', 42003))
            for bad in [dict(profile='../blue'), dict(protocol='unknown'), dict(udp_port=True),
                        dict(fallback_direct=True), dict(fallback_direct=0), dict(extra=True)]:
                path.write_text(json.dumps({**config, **bad}))
                with self.assertRaises(ValueError):
                    chain.route('joker-blue', root)


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_split_dns(self):
        routes = Mock(starts=[1], return_value=True)
        with patch.object(dual, 'direct_routes', routes), patch.object(
                asyncio.get_running_loop(), 'getaddrinfo') as dns:
            dns.return_value = [(0, 0, 0, '', ('10.10.34.35', 443))]
            self.assertIsNone(await dual.chain_target('example.org', 443, None))
            dns.return_value = [(0, 0, 0, '', ('185.147.179.11', 443))]
            self.assertEqual(await dual.chain_target('example.org', 443, None), '185.147.179.11')
            routes.return_value = False
            self.assertIsNone(await dual.chain_target('example.org', 443, None))

    async def test_resolve_at_exit(self):
        with patch.object(dual, 'upstream_socket', '/chain'), patch.object(
                dual, 'via_upstream', side_effect=ConnectionRefusedError) as upstream, patch.object(
                asyncio.get_running_loop(), 'getaddrinfo') as dns, patch.object(dual, 'send'):
            await dual.connect(42, 'example.org', 443)
            await dual.connect(43, 'bad\r\nHost', 443)
            upstream.assert_awaited_once_with('/chain', 'example.org', 443)
            dns.assert_not_called()

    async def test_upstream_only(self):
        reader = asyncio.StreamReader()
        reader.feed_data(b'HTTP/1.1 200 Connection established\r\n\r\nhello')
        writer = Mock(drain=AsyncMock())
        with patch.object(asyncio, 'open_unix_connection', AsyncMock(return_value=(reader, writer)), create=True):
            r, w = await dual.via_upstream('/example', '1.1.1.1', 443)
            self.assertIs(w, writer)
            self.assertEqual(await r.readexactly(5), b'hello')
            self.assertTrue(writer.write.call_args.args[0].startswith(b'CONNECT 1.1.1.1:443 '))

    async def test_rejection_closes_socket(self):
        reader = asyncio.StreamReader()
        reader.feed_data(b'HTTP/1.1 502 Bad Gateway\r\n\r\n')
        writer = Mock(drain=AsyncMock())
        with patch.object(asyncio, 'open_unix_connection', AsyncMock(return_value=(reader, writer)), create=True):
            with self.assertRaises(ConnectionError):
                await dual.via_upstream('/example', '1.1.1.1', 443)
            writer.close.assert_called_once()

    async def test_no_direct_fallback(self):
        with patch.object(dual, 'upstream_socket', '/offline'), patch.object(
                dual, 'via_upstream', side_effect=ConnectionRefusedError) as upstream, patch.object(
                asyncio, 'open_connection') as direct, patch.object(dual, 'send') as send:
            await dual.connect(42, '1.1.1.1', 443)
            await dual.connect(43, '127.0.0.1', 443)
            await dual.connect(44, '1.1.1.1', 22)
            upstream.assert_awaited_once_with('/offline', '1.1.1.1', 443)
            direct.assert_not_called()
            self.assertEqual(send.await_count, 3)
