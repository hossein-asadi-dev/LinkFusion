"""Offline checks for the private hotspot control pipe and TUN supervisor."""
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'client'))
import LinkFusionTun as helper
import windows_routing as routing
import link_test
import relay_upload


class HotspotTests(unittest.TestCase):
    def setUp(self):
        self.route = routing.Routing(full=True)
        self.pipe = self.route.channel = Mock()
        self.pipe.recv.return_value = b'W'
        self.key = b'0123abcd'*4

    def test_command_names_are_reserved(self):
        self.assertFalse({b'H', b'J'} & (link_test.TESTS.keys() | relay_upload.COMMANDS.keys()))

    def test_basic_tun_and_closed_sessions_cannot_share(self):
        self.route.full = False
        self.route.share_command(b'H', io.BytesIO(self.key).read)
        self.route.full = True
        self.route.stopped.set()
        self.route.share_command(b'H', io.BytesIO(self.key).read)
        self.pipe.sendall.assert_not_called()

    def test_short_or_invalid_key_does_not_change_routing(self):
        for key in (b'', b'x'*32, self.key[:-1]):
            self.route.share_command(b'H', io.BytesIO(key).read)
        self.pipe.sendall.assert_not_called()

    @patch('builtins.print')
    def test_fragmented_start_and_independent_stop(self, output):
        stream = io.BytesIO(self.key+b'Y')
        self.route.share_command(b'H', lambda n: stream.read(min(n, 3)))
        self.assertEqual(stream.read(), b'Y')
        self.pipe.sendall.assert_called_once_with(b'H'+self.key)
        output.assert_called_once_with('hotspot W', flush=True)
        self.pipe.recv.side_effect = [b'0', b'\x00', b'\x02', b'{', b'}']
        self.route.exchange(b'S')
        self.pipe.recv.side_effect = None
        self.assertEqual(self.route.sharing, b'0')
        self.pipe.recv.return_value = b'Q'
        self.route.share_command(b'J', None)
        self.pipe.sendall.assert_called_with(b'J')
        self.assertFalse(self.route.stopped.is_set())
        self.pipe.close.assert_not_called()
        self.assertNotIn(self.key.decode(), str(output.call_args_list))

    def test_helper_handles_incomplete_request(self):
        sock = Mock()
        sock.recv.side_effect = [b'abc', b'']
        with self.assertRaises(ConnectionError):
            helper.receive_key(sock)
        sock.settimeout.assert_called_with(.3)

    def test_worker_lifetime_and_shutdown(self):
        worker = helper.Hotspot.__new__(helper.Hotspot)
        worker.process = Mock()
        worker.process.stdout = io.BytesIO(b'?\n0\nL\n')
        worker.closing = worker.waiting = False
        worker.state = b'W'
        worker.read()
        self.assertTrue(worker.waiting)
        self.assertEqual(worker.status(), b'L')
        worker.stop()
        worker.process.stdin.close.assert_called_once()
        worker.process.poll.return_value = None
        self.assertEqual(worker.status(), b'Q')
        worker.process.poll.return_value = 0
        self.assertEqual(worker.status(), b'O')
        worker.process.poll.return_value = 2
        self.assertEqual(worker.status(), b'X')
        worker.process.wait.side_effect = helper.sp.TimeoutExpired('worker', 12)
        self.assertFalse(worker.close())
        worker.process.kill.assert_not_called()

    @unittest.skipUnless(sys.platform == 'win32', 'Windows process flags')
    def test_key_is_never_passed_on_command_line(self):
        process = Mock(stdout=io.BytesIO(b'B\n'), stdin=io.BytesIO())
        with patch.object(helper.sp, 'Popen', return_value=process) as launch, \
             patch.object(helper.threading, 'Thread'):
            worker = helper.Hotspot(self.key)
            self.assertEqual(process.stdin.getvalue(), self.key+b'\n')
            self.assertNotIn(self.key.decode(), str(launch.call_args))
            self.assertFalse(worker.closing)
            with self.assertRaises(ValueError):
                helper.Hotspot(b'x'*32)
            launch.assert_called_once()
