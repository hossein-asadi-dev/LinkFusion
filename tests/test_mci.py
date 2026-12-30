import json
import pathlib
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'client'))
import mci


class InternetTests(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()
        self.proxy = 'http://127.0.0.1:18765'

    def test_exact_bytes_and_one_target_per_run(self):
        with patch.object(mci, 'discover', return_value=('benchmark1.mci.ir', 'payload/a', 'available/b')) as discover, \
             patch.object(mci, 'request', side_effect=[(b'', {}, 2), (b'{"status":200}', {}, 1)]) as request:
            self.assertAlmostEqual(mci.transfer(False, 512000, self.proxy, self.cancel), 4.194304)
            self.assertEqual(request.call_args.kwargs['download'], 1048576)
            self.assertAlmostEqual(mci.transfer(True, 64000, self.proxy, self.cancel), .512)
            self.assertEqual(len(request.call_args.kwargs['body']), 64000)
            discover.assert_called_once_with(self.proxy, self.cancel)

    def test_failed_ack_is_not_a_speed(self):
        with patch.object(mci, 'discover', return_value=('benchmark1.mci.ir', 'payload/a', 'available/b')), \
             patch.object(mci, 'request', return_value=(b'{"status":403}', {}, 1)):
            with self.assertRaises(RuntimeError):
                mci.transfer(True, 64000, self.proxy, self.cancel)

    def test_reject_unexpected_destination(self):
        from email.message import Message
        headers = Message()
        headers['Set-Cookie'] = 'session=temp; Secure'
        servers = [{'server': 'https://other.invalid', 'dlURL': 'payload/a', 'ulURL': 'available/b'}]
        with patch.object(mci, 'request', side_effect=[
            (b'<meta name="csrf-token" content="example">', headers, 1),
            (json.dumps({'servers': servers}), headers, 1),
        ]):
            with self.assertRaisesRegex(RuntimeError, 'No supported MCI'):
                mci.discover(self.proxy, self.cancel)
