import asyncio
import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
import stability
from selection import Selector


class StabilityTests(unittest.TestCase):
    def setUp(self):
        self.selector = Selector(2, 0, self.fail)
        self.selector.up, self.selector.down = (2,), (1,)
        self.events = []
        self.now = 0.
        self.sizes = []
        self.lanes = [SimpleNamespace(
            ack_bytes=1000, ack_count=2, ack_time=.02, wire_bytes=5_000_000,
            switch_stats=lambda now:(2,1.,''), recovered=0, redirected=0,
            retry=SimpleNamespace(pushes=300, retransmits=15)) for _ in range(2)]

    def simulate(self, upload, minutes=1, mb=1, adaptive=False):
        sleep = asyncio.sleep

        async def advance(seconds):
            self.now += seconds
            await sleep(0)

        async def send(port, lanes, count, sample):
            if not adaptive:self.assertEqual(self.selector.up, (1,2))
            self.assertEqual(count, 1)
            self.sizes.append(len(sample))
            return await upload()

        with patch.object(stability,'monotonic',lambda:self.now), \
                patch.object(asyncio,'sleep',advance), \
                patch.object(stability.relay_upload,'upload',send):
            stability.run(self.selector, self.lanes, lambda **e:self.events.append(e), minutes, mb, adaptive)
        self.assertEqual((self.selector.up,self.selector.down),((2,),(1,)))
        self.assertLessEqual(sum(self.sizes), mb*stability.MB)
        return self.events[-2]['stability'], self.events[-1]['done']

    def test_control_framing(self):
        self.assertEqual(stability.command(10,20,True),b'V001000020')
        for pair in [(1,1),(10,20),(1440,10000)]:
            packet = stability.command(*pair)
            self.assertEqual(packet[:1],b'S')
            stream = io.BytesIO(packet[1:]+b'X')
            self.assertEqual(stability.read_settings(lambda n:stream.read(min(2,n))),pair)
            self.assertEqual(stream.read(),b'X')
        for data in [b'00010000',b'0010x0001',b'000000010',b'000100000',b'144100001',b'000110001']:
            with self.assertRaises(ValueError):
                stability.read_settings(io.BytesIO(data).read)

    def test_duration_retries_and_transient_timeout(self):
        async def upload():
            lane = self.lanes[0]
            lane.wire_bytes += self.sizes[-1] + 100
            lane.retry.pushes += 100
            lane.retry.retransmits += 12 if len(self.sizes)==1 else 0
            lane.switch_stats = lambda now:(3,1.3,'silent')
            if len(self.sizes)==1:
                raise TimeoutError
            return dict(rate=len(self.sizes))

        stats, reason = self.simulate(upload)
        self.assertEqual(reason,'Duration reached')
        self.assertEqual((stats['elapsed'],stats['passed'],stats['failed']),(60,5,1))
        self.assertEqual(stats['speeds'],[2,4,6])
        self.assertEqual(stats['reserved'],sum(self.sizes))
        self.assertEqual(stats['wire'],sum(self.sizes)+600)
        lane, idle = stats['lanes']
        self.assertEqual((lane['pushes'],lane['retries'],lane['retry_pct']),(600,12,2))
        self.assertEqual((lane['switches'],lane['switch_ms']),(1,300))
        self.assertIsNone(idle['retry_pct'])
        points = [e['point'] for e in self.events if 'point' in e]
        self.assertEqual([p['rate'] for p in points],[None,2,3,4,5,6])
        self.assertEqual([p['links'][0]['retry'] for p in points],[12,0,0,0,0,0])
        self.assertIsNone(points[1]['links'][1]['share'])
        self.assertEqual([p['size'] for p in points],self.sizes)
        self.assertTrue(all(b['start']>=a['time'] for a,b in zip(points,points[1:])))

    def test_point_uses_round_rates_and_detects_rerouting(self):
        rows = [dict(mbps=2, retry_pct=3, ack_ms=75, recovered=0, switches=1),
                dict(mbps=6, retry_pct=0, ack_ms=40, recovered=0)]
        p = stability.sample_point(1,2,500000,7.9,rows)
        self.assertEqual(p['links'][0],dict(speed=2, retry=3, ack=75, share=25))
        self.assertEqual(p['links'][1]['share'],75)
        self.assertTrue(p['rerouted'])
        self.assertEqual(p['rate'],7.9)

    def test_adaptive_load_budget_and_real_decisions(self):
        self.selector.set_adaptive(True)
        async def upload():
            self.now += 1
            self.selector.observe(self.now,[.01,8],[6,.01],{1,2},set())
            self.lanes[0].wire_bytes += self.sizes[-1]+5000
            return dict(rate=6)
        stats, reason = self.simulate(upload,mb=14,adaptive=True)
        self.assertEqual(reason,'Stopped at data limit')
        self.assertLess(stats['elapsed'],60)
        decisions = [e['route'] for e in self.events if 'route' in e]
        self.assertEqual([(e['action'],e['group']) for e in decisions],[('Trial',(1,)),('Kept',(1,))])
        self.assertIsNone(self.selector.upload_events)
        self.assertIsNone(self.selector.policies[1].trial)

    def test_adaptive_load_needs_opt_in_and_two_links(self):
        with patch.object(stability.relay_upload,'upload') as send:
            stability.run(self.selector,self.lanes,lambda **e:self.events.append(e),1,1,True)
            send.assert_not_called()
        self.assertIn('Enable Adaptive links',self.events[-1]['done'])
        self.assertEqual(self.selector.up,(2,))

    def test_tiny_tail_is_visible_but_excluded_from_speeds_and_adaptation(self):
        self.selector.set_adaptive(True)
        async def upload():
            tiny = self.sizes[-1] < 100000
            self.assertEqual(self.selector.ignore_upload,tiny)
            if tiny:
                for t in range(5):
                    self.selector.observe(t,[0,0],[.01,5],{1,2},set(),[(100,4),(100,0)])
            return dict(rate=1 if tiny else 12)
        stats, reason = self.simulate(upload,adaptive=True)
        self.assertEqual(stats['speeds'],[12,12,12])
        self.assertEqual(stats['excluded'],1)
        self.assertEqual(stats['passed'],3)
        self.assertEqual(stats['reserved'],sum(self.sizes))
        self.assertFalse(any('route' in e for e in self.events))
        last = [e['point'] for e in self.events if 'point' in e][-1]
        self.assertEqual(last['rate'],1)
        self.assertIn('excluded',last['note'])
        self.assertFalse(self.selector.ignore_upload)

    def test_all_tiny_periodic_samples_still_count_as_successes(self):
        async def upload():return dict(rate=1)
        stats,_ = self.simulate(upload,minutes=2)
        self.assertEqual(stats['speeds'],[])
        self.assertGreater(stats['passed'],0)
        self.assertEqual(stats['passed'],stats['excluded'])

    def test_traffic_on_other_link_shrinks_then_stops_uploads(self):
        async def upload():
            self.lanes[1].wire_bytes += 950_000 if len(self.sizes)==1 else 48_000
            return dict(rate=1)
        stats, reason = self.simulate(upload)
        self.assertEqual(reason,'Stopped at data limit')
        self.assertEqual(len(self.sizes),2)
        self.assertLessEqual(self.sizes[0],stability.MB/6)
        self.assertEqual(self.sizes[1],40000)
        self.assertGreaterEqual(stats['elapsed'],50)
        self.assertEqual(stats['wire'],998000)

    def test_cancel_or_limit_during_stalled_upload(self):
        for cancel in (True,False):
            async def stall():
                if cancel:
                    self.selector.cancel.set()
                else:
                    self.lanes[0].wire_bytes += 1_000_000
                try:
                    await asyncio.Future()
                finally:
                    self.closed = True
            self.closed = False
            self.sizes.clear()
            self.selector.cancel.clear()
            stats, reason = self.simulate(stall)
            self.assertEqual(reason,'Canceled' if cancel else 'Stopped at data limit')
            self.assertTrue(self.closed)
            self.assertEqual(stats['passed'],0)
            self.assertEqual(stats['reserved'],self.sizes[0])

    def test_no_burst_after_failure_and_one_link(self):
        self.lanes.pop()
        self.selector.ids = (1,)
        self.selector.up = (1,)
        async def unavailable(*args):
            raise RuntimeError('No receiver')
        with patch.object(stability.relay_upload,'upload',unavailable):
            stability.run(self.selector, self.lanes, lambda **e:self.events.append(e), 1440, 1)
        self.assertEqual(self.events[-1]['done'],'No receiver')
        self.assertEqual(self.events[-2]['stability']['failed'],1)
        self.assertLess(self.events[-2]['stability']['reserved'],20000)
