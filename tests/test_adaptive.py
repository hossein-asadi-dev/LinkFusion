import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
from selection import Selector


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        def send(message):
            self.sent.append(message)
            self.s.confirm(message)
        self.s = Selector(2, 18765, send)
        self.s.up = self.s.down = (1, 2)
        self.s.set_adaptive(True)
        self.now = 0

    def traffic(self, seconds, down=(0, 0), up=(0, 0), bad=(), live=(1, 2)):
        for _ in range(seconds):
            self.now += 1
            self.s.observe(self.now, down, up, set(live), set(bad))
            if self.s.switch:
                self.s.switch.join(1)
                self.assertFalse(self.s.switch.is_alive())

    @patch('network_tasks.transfer', side_effect=AssertionError('unexpected active test'))
    def test_independent_switches_and_recovery_with_real_payload_only(self, transfer):
        self.traffic(5, (5, 6), (4, 4))
        self.traffic(5, (.1, 5), (4, .1))
        self.assertEqual((self.s.down, self.s.up), ((2,), (1,)))
        self.traffic(5, (0, 6), (5, 0))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][12:], bytes([2]))
        for _ in range(65):
            self.traffic(1, (0, 6))
            if self.s.down == (1, 2):
                break
        self.assertEqual(self.s.down, (1, 2))
        self.traffic(5, (4, 6))
        self.assertEqual((self.s.down, self.s.up), ((1, 2), (1,)))
        transfer.assert_not_called()

    def test_traffic_drop_on_single_link_and_rollback(self):
        self.s.up = (2,)
        self.s.samples = {1: 4, 2: 8}, {}
        self.traffic(5, up=(0, 8))
        self.traffic(5, up=(0, 3))
        self.assertEqual(self.s.up, (1, 2))
        self.traffic(5, up=(1, 2.1))
        self.assertEqual(self.s.up, (2,))
        self.traffic(30, up=(0, 3))
        self.assertEqual(self.s.up, (2,))
        self.assertFalse(self.sent)

    def test_no_idle_or_transient_change_and_no_last_link_drop(self):
        self.traffic(120, bad=(1,))
        self.traffic(10, (5, 6), (4, 4))
        self.traffic(2, (0, 5), (4, 0), bad=(1,))
        self.traffic(5, (5, 6), (4, 4))
        self.traffic(30, (0, 4), (0, 5), live=(2,))
        self.assertFalse(self.sent)
        self.assertEqual(self.s.up, (1, 2))

    def test_unhealthy_path_and_idle_trial_rollback(self):
        self.traffic(6, down=(2, 6), up=(4, 4), bad=(1,))
        self.assertEqual(self.s.down, (2,))
        self.traffic(4)
        self.assertEqual(self.s.down, (1, 2))
        self.assertEqual(self.s.up, (1, 2))

    def test_no_switch_while_testing_or_disabled(self):
        done = threading.Event()
        self.s.start(done.wait, 2)
        self.traffic(10, (0, 5), (4, 0))
        done.set()
        self.s.worker.join()
        self.s.set_adaptive(False)
        self.traffic(10, (0, 5), (4, 0))
        self.assertFalse(self.sent)
        self.assertEqual(self.s.up, (1, 2))

    def test_stability_worker_records_rollback_without_changing_download(self):
        ready, done = threading.Event(), threading.Event()
        self.s.up = (2,)
        def watch():
            with self.s.stability_uploads(True) as events:
                self.choices = events
                ready.set()
                done.wait(3)
        self.s.start(watch)
        self.assertTrue(ready.wait(1))
        self.traffic(5, (.01,5), (4,.01))
        self.assertEqual(self.s.up,(1,))
        self.traffic(5, (.01,5), (1,0))
        self.assertEqual(self.s.up,(1,2))
        self.assertFalse(self.sent)
        done.set()
        self.s.worker.join(1)
        self.assertFalse(self.s.worker.is_alive())
        self.assertEqual([action for _,action,_,_ in self.choices],['Trial','Reverted'])
        self.assertIn('share',self.choices[0][3])
        self.assertIn('required',self.choices[1][3])
        self.assertEqual(self.s.up,(2,))
        self.assertIsNone(self.s.upload_events)

    def test_disabling_mid_trial_restores_both_choices(self):
        self.traffic(5, (.1, 5), (4, .1))
        self.assertEqual((self.s.down, self.s.up), ((2,), (1,)))
        self.s.set_adaptive(False)
        self.assertEqual((self.s.down, self.s.up), ((1, 2), (1, 2)))
        self.assertEqual(self.sent[-1][12:], bytes([1, 2]))

    def test_persistent_kcp_imbalance_reduces_and_recovers_in_steps(self):
        with self.s.stability_uploads(True) as events:
            for t in range(1,11):
                self.s.observe(t,[0,0],[4,9],{1,2},set(),[(100,4),(300,1)])
                self.assertEqual(self.s.retry_policy.weights.get(1,100),max(55,100-15*(t//3)))
                self.assertNotIn(2,self.s.retry_policy.weights)
            self.assertEqual([e[1] for e in events],['Weight 85%','Weight 70%','Weight 55%'])
            self.assertIn('4.00%',events[0][3])
            self.assertIn('0.33%',events[0][3])
            for t in range(11,22):
                self.s.observe(t,[0,0],[3,9],{1,2},set(),[(100,0),(300,0)])
            self.assertEqual(self.s.retry_policy.weights,{})
            self.assertEqual([e[1] for e in events][-3:],['Weight 70%','Weight 85%','Weight 100%'])
            self.assertEqual(self.s.up,(1,2))
            self.assertFalse(self.sent)

    def test_retry_evidence_requires_traffic_persistence_and_good_peer(self):
        for t in range(1,21):
            counts = ([(10,5),(100,0)] if t<=5 else
                      [(100,25 if t==8 else 0),(100,0)] if t<=10 else
                      [(100,6),(100,5)] if t<=15 else [(100,6),(100,0)])
            bad = {2} if t>15 else set()
            self.s.observe(t,[0,0],[4,9],{1,2},bad,counts)
            self.assertFalse(self.s.retry_policy.weights)

    def test_no_retry_penalty_after_failover_or_disabling_adaptive(self):
        for t in range(1,4):
            self.s.observe(t,[0,0],[4,9],{1,2},set(),[(100,4),(200,0)])
        self.assertEqual(self.s.retry_policy.weights,{1:85})
        self.s.observe(4,[0,0],[4,0],{1},set(),[(100,4),(0,0)])
        self.assertFalse(self.s.retry_policy.weights)
        for t in range(5,8):
            self.s.observe(t,[0,0],[4,9],{1,2},set(),[(100,4),(200,0)])
        self.assertTrue(self.s.retry_policy.weights)
        self.s.set_adaptive(False)
        self.assertFalse(self.s.retry_policy.weights)

    def test_stalled_path_is_replaced_only_in_busy_direction(self):
        self.s.down = self.s.up = (1,)
        self.traffic(5, down=(2, 0), bad=(1,))
        self.assertEqual(self.s.down, (2,))
        self.traffic(5, down=(0, 5))
        self.assertEqual((self.s.down, self.s.up), ((2,), (1,)))

    def test_no_credit_for_unused_path_when_speed_recovers(self):
        self.s.down = (1,)
        self.s.samples = {}, {1: 8, 2: 5}
        self.traffic(5, down=(2, 0))
        self.assertEqual(self.s.down, (1, 2))
        self.traffic(5, down=(8, 0))
        self.assertEqual(self.s.down, (1,))

    def test_lost_confirmation_restores_with_newer_revision(self):
        def send(message):
            self.sent.append(message)
            if message[12:] == bytes([1, 2]):
                self.s.confirm(message)
        self.s.send = send
        with patch.object(self.s.ack, 'wait', lambda _: self.s.ack.is_set()):
            self.traffic(5, down=(0, 5), up=(4, 0))
        self.assertEqual((self.s.down, self.s.up), ((1, 2), (1,)))
        self.assertGreater(self.sent[-1][4:12], self.sent[0][4:12])
        self.assertIsNone(self.s.policies[0].trial)
