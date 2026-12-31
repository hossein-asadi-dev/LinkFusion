import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
import reconnect
import relay_profiles


class ReconnectTests(unittest.TestCase):
    def test_backoff_and_cancel(self):
        stop = Mock()
        stop.wait.return_value = False
        for n, delay in enumerate((3, 5, 10, 30, 30)):
            report = Mock()
            self.assertTrue(reconnect.countdown(n, stop, report))
            self.assertEqual(report.call_args_list,
                             [call('retry', n+1, i) for i in range(delay, -1, -1)])
        stop.wait.return_value = True
        report = Mock()
        self.assertFalse(reconnect.countdown(4, stop, report))
        report.assert_called_once_with('retry', 5, 30)

    def test_manual_stop_during_backoff(self):
        sess = reconnect.Session('UDP', ['--control'])
        sess.established = True
        def stop(*args):
            with patch.object(reconnect, 'read_exact', return_value=b'!'):
                sess.controls()
            return False
        with patch.dict(os.environ, LINKFUSION_RELAY='demo'), patch.object(
                relay_profiles,'connection',return_value={'server':'192.0.2.1'}), patch.object(
                sess,'serve',return_value='UDP inactive') as attempt, patch.object(
                reconnect,'countdown',side_effect=stop), patch.object(reconnect.threading,'Thread'):
            sess.run()
            self.assertTrue(sess.stop.is_set() and sess.manual)
            attempt.assert_called_once()

    def test_permanent_failures_and_initial_failure_stop(self):
        for state, reason in [(True, 'Daily data limit reached'), (True, 'Config limit: 1 link'),
                              (False, 'UDP inactive'), (True, 'Access revoked')]:
            sess = reconnect.Session('UDP', [])
            sess.established = state
            with patch.dict(os.environ, LINKFUSION_RELAY='demo'), patch.object(
                    relay_profiles,'connection',return_value={'server':'192.0.2.1'}), patch.object(
                    sess,'serve',return_value=reason), patch.object(reconnect.threading,'Thread'), patch.object(
                    reconnect,'countdown') as delay:
                with self.assertRaises(RuntimeError):
                    sess.run()
                delay.assert_not_called()

    def test_reuse_route_on_replacement(self):
        sess = reconnect.Session('UDP', ['--tun','--kill-switch'])
        sess.established = True
        sess.attempt = 3
        sess.route = Mock()
        sess.child = object()
        sess.events.put((object(), b'failed stale'))
        sess.events.put((sess.child, b'ready'))
        sess.events.put((sess.child, None))
        with patch.object(sess, 'launch'), patch.object(reconnect,'announce') as show:
            self.assertEqual(sess.serve('192.0.2.1'), 'Transport disconnected')
            sess.route.start.assert_not_called()
            sess.route.healthy.assert_called_once()
            show.assert_called_once_with('ready')
            self.assertEqual(sess.attempt, 0)
