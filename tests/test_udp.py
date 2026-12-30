import pathlib
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'client'))
import dual
try:
    with patch.object(dual,'server',True):
        import udp
except ModuleNotFoundError as exc:
    if exc.name not in ('kcp', 'cryptography'):
        raise
    raise unittest.SkipTest('Install KCP and cryptography for UDP tests') from exc


class TestControl(unittest.IsolatedAsyncioTestCase):
    async def test_echoes_kcp_buffers_and_rejects_stale_choices(self):
        # KCP delivers bytearrays and only accepts bytes in enqueue.
        replies = []

        class FakeKCP:
            def receive(self, data):
                self.data = data

            def get_all_received(self):
                return [bytearray(self.data)]

            def enqueue(self, packet):
                if type(packet) is not bytes:
                    raise TypeError('Expected bytes')
                replies.append(packet)

        with patch.multiple(udp, server=True, pick_rev=0, selected=()), \
             patch.object(udp, 'paths', [1, 2], create=True):
            lane = udp.Lane(0)
            lane.k = FakeKCP()
            ping = b'Q' + struct.pack('!d', 1.)
            pick = b'pick' + struct.pack('!QB', 2, 2)
            stale = b'pick' + struct.pack('!QB', 1, 1)
            for i, message in enumerate([ping, pick, pick, stale]):
                lane.receive_kcp(message)
            self.assertEqual(udp.selected, (2,))
            self.assertEqual(replies, [ping, pick, pick])
