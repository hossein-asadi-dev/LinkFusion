import asyncio
import ipaddress
import json
from pathlib import Path
import socket
import struct
import sys
import unittest
from unittest.mock import patch, Mock, AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'client'))
import dual
import full_transport as ft
import LinkFusionTun as helper
import windows_routing as routing


class FullRoutingTests(unittest.TestCase):
    def test_dual_stack_without_direct_fallback(self):
        for mode in ('udp', 'mptcp'):
            config = json.loads(helper.config('192.0.2.9', mode, True))
            tun, = config['inbounds']
            self.assertEqual({ipaddress.ip_interface(a).version for a in tun['address']}, {4,6})
            self.assertIn('192.0.2.9/32', tun['route_exclude_address'])
            self.assertEqual(tun['dns_mode'], 'hijack')
            self.assertEqual(tun['mtu'], 1500)
            self.assertTrue(tun['strict_route'])
            self.assertEqual(config['route']['final'], 'relay')
            self.assertEqual(config['route']['rules'], [dict(port=53,action='hijack-dns')])
            self.assertEqual(config['dns']['servers'][0]['detour'], 'relay')
            proxy, = config['outbounds']
            self.assertEqual(proxy['type'], 'socks')
            self.assertEqual(proxy['udp_over_tcp'], dict(enabled=True,version=2))

    def test_outbound_filters(self):
        def match(ip, ranges):
            ip = ipaddress.ip_address(ip)
            for pair in ranges:
                start, end = map(ipaddress.ip_address, pair.split('-'))
                if start.version == ip.version and start <= ip <= end:
                    return True
            return False
        public4, public6, udp, tcp = helper.firewall_plan('192.0.2.42')
        self.assertFalse(match('192.0.2.42', public4['remote']))
        self.assertFalse(match('192.168.10.8', public4['remote']))
        for remote in ['192.0.2.41','192.0.2.43','1.1.1.1']:
            self.assertTrue(match(remote, public4['remote']))
        self.assertTrue(match('2606:4700:4700::1111', public6['remote']))
        for rule, tun, src in ((public4,helper.TUN4,'192.168.1.7'),
                               (public6,helper.TUN6,'2001:db8::4')):
            for item in (rule, udp, tcp):
                self.assertFalse(match(tun,item['local']))
                self.assertTrue(match(src,item['local']))
        self.assertEqual({udp['protocol'],tcp['protocol']},{'TCP','UDP'})

    def test_manual_release_only(self):
        for explicit in (True,False):
            route = routing.Routing(full=True,guard=True)
            channel = route.channel = Mock()
            route.close(manual=explicit)
            route.close(manual=True)
            if explicit:
                channel.sendall.assert_called_once_with(b'D')
            else:
                channel.sendall.assert_not_called()
        with self.assertRaises(ValueError):
            routing.Routing(guard=True)

    def test_joker_blue_health_fallback_only_for_full_tunnel(self):
        with patch.dict(routing.os.environ, LINKFUSION_RELAY='joker-blue'), patch.object(
                routing, 'reachable', side_effect=[False, True, False]) as check:
            self.assertTrue(routing.Routing(full=True).healthy())
            check.assert_called_with(False, True, domestic=True)
            self.assertFalse(routing.Routing().healthy())
        with patch.dict(routing.os.environ, LINKFUSION_RELAY='blue'), patch.object(
                routing, 'reachable', return_value=False) as check:
            self.assertFalse(routing.Routing(full=True).healthy())
            check.assert_called_once_with(False, True)

    def test_udp_preflight_without_windows_changes(self):
        with patch.object(helper,'binary'), patch.object(routing,'adapter_state',return_value=b'absent'), \
             patch.object(routing,'reachable',return_value=True), patch.object(ft,'probe_udp',return_value=False), \
             patch.object(routing,'elevate') as launch:
            with self.assertRaisesRegex(RuntimeError,'UDP DNS'):
                routing.Routing(full=True).start('192.0.2.7','udp')
            launch.assert_not_called()

    def test_public_only(self):
        blocked = {'1.1.1.1', '2606:4700:4700::1111'}
        for host in (*blocked, '10.0.0.1','169.254.169.254','127.0.0.1','::1','fd00::1',
                     '::ffff:127.0.0.1','64:ff9b::a00:1','fe80::1','ff02::1','2002:0101:0101::'):
            self.assertFalse(ft.public(host, blocked))
        for host in ('8.8.8.8','2001:4860:4860::8888'):
            self.assertTrue(ft.public(host, blocked))


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_hotspot_and_tun_use_the_same_full_session_budget(self):
        for full, active, socks, allowed in (
                (False, 63, False, True), (False, 64, False, False),
                (True, 64, False, True), (True, 64, True, True),
                (True, 255, False, True), (True, 255, True, True),
                (True, 256, False, False), (True, 256, True, False)):
            with self.subTest(full=full, active=active, socks=socks):
                reader, writer = asyncio.StreamReader(), Mock()
                host = b'example.org'
                if socks:
                    reader.feed_data(b'\x05\x01\x00\x05\x01\x00\x03'+bytes([len(host)])+host+b'\x01\xbb')
                else:
                    reader.feed_data(b'CONNECT example.org:443 HTTP/1.1\r\n\r\n')
                streams = dict.fromkeys(range(active))
                async def accept(stream_id, dest):
                    self.assertEqual(dest, b'example.org:443')
                    streams[stream_id-2**31].set_result(b'OK')
                send = AsyncMock(side_effect=accept)
                argv = ['udp.py', '--full'] if full else ['udp.py']
                with patch.object(sys, 'argv', argv), patch.multiple(
                        dual, streams=streams, lanes=[object()], send=send, relay=AsyncMock()):
                    await dual.client(reader, writer)
                response = writer.write.call_args.args[0]
                if socks:
                    self.assertEqual(response, ft.OK if allowed else ft.ERROR)
                else:
                    self.assertTrue(response.startswith(b'HTTP/1.1 200 ' if allowed else b'HTTP/1.1 503 '))
                self.assertEqual(send.await_count, int(allowed))
                self.assertEqual(len(streams), active+int(allowed))

    async def test_socks_connect_v6(self):
        reader = asyncio.StreamReader()
        reader.feed_data(b'\x01\x00\x05\x01\x00\x04'+socket.inet_pton(socket.AF_INET6,'2001:db8::3')+b'\x01\xbb')
        writer = Mock()
        self.assertEqual(await ft.socks_connect(reader, writer), b'2001:db8::3:443')
        writer.write.assert_called_once_with(b'\x05\x00')

    async def test_uot_frames_preserve_datagram_boundaries(self):
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as echo:
            echo.bind(('127.0.0.1', 0))
            echo.setblocking(False)
            port = struct.pack('!H',echo.getsockname()[1])
            addr = socket.inet_aton('127.0.0.1')+port
            for connected in (False,True):
                stream = ft.DatagramStream()
                replies = asyncio.Queue()
                prefix = b'' if connected else b'\0'+addr
                header = bytes([connected,1])+addr
                with patch.object(ft,'public',return_value=True):
                    task = asyncio.create_task(stream.serve(replies.put,set()))
                    try:
                        stream.write(header[:2])
                        stream.write(header[2:]+prefix+b'\0\x03abc'+prefix+b'\0\x02xy')
                        for msg in (b'abc',b'xy'):
                            data, peer = await asyncio.wait_for(loop.sock_recvfrom(echo,256),2)
                            self.assertEqual(data,msg)
                            echo.sendto(data,peer)
                            self.assertEqual(await asyncio.wait_for(replies.get(),2),
                                             prefix+struct.pack('!H',len(msg))+msg)
                    finally:
                        stream.close()
                        await asyncio.gather(task,return_exceptions=True)
