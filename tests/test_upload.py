"""Deterministic, in-memory uplinks. No sockets or Cloudflare requests."""
import heapq
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
import dual
import upload


def simulate(links, size, legacy=False, hints=True, weights=None):
    """Serialize each frame on a simulated link, then return its tunnel ACK."""
    now = 0.
    clock = SimpleNamespace(monotonic=lambda: now)
    paths = []
    for speed, ping in links:
        lane = SimpleNamespace(ping=ping, upload_hint=speed if hints else None,
                               ack_count=0, ack_time=0., free=0., sent=0)
        paths.append((dual.PathState if legacy else upload.UploadPath)(lane))
    chunk = 32768 if legacy else upload.CHUNK
    seq, pending, remaining = 0, [], size
    last_arrival = worst_gap = 0.
    with patch.object(dual, 'time', clock), patch.object(upload, 'time', clock), \
            patch.object(dual, 'credit'):
        while remaining:
            length = min(chunk, remaining)
            n = length + 12
            for idx,path in enumerate(paths):
                if legacy:
                    path.window = min(path.window, max(66000, min(196608, int(path.rate*.055))))
                else:
                    path.refresh(weights[idx] if weights else 100)
            options = [j for j, p in enumerate(paths) if p.flight+n <= p.window]
            if not options:
                now, ack, path = heapq.heappop(pending)
                path.ack(ack)
                continue
            j = min(options, key=lambda k: paths[k].cost(n))
            path = paths[j]
            speed, ping = links[j]
            seq += 1
            path.reserve(seq, n, now)
            remaining -= length
            lane = path.w
            lane.sent += length
            lane.free = max(now, lane.free) + n/(speed*125000)
            arrival = lane.free + ping/2000
            worst_gap = max(worst_gap, last_arrival-arrival)
            last_arrival = max(arrival, last_arrival)
            heapq.heappush(pending, (lane.free+ping/1000, seq, path))
    return size*8e-6/last_arrival, [p.w.sent/size for p in paths], worst_gap


class UploadTests(unittest.TestCase):
    def test_lower_weight_shifts_real_bytes_without_starving_path(self):
        shares = [simulate([(4.5,76),(10,42)],5_000_000,weights=(w,100))[1][0]
                  for w in (100,85,70,55)]
        self.assertTrue(all(b<a for a,b in zip(shares,shares[1:])))
        self.assertGreater(shares[-1],.1)

    def test_asymmetric_links(self):
        links = [(4.5, 45), (9.47, 6)]
        for size in (1_000_000, 5_000_000, 10_000_000):
            with self.subTest(size=size):
                old = simulate(links, size, legacy=True)
                speed, shares, gap = simulate(links, size)
                # The lossless legacy case already approaches line rate on
                # long transfers. Check utilization and reordering separately.
                self.assertGreater(speed, .99*old[0])
                self.assertGreater(speed, .96*13.97)
                if size == 1_000_000:
                    self.assertGreater(speed, old[0])
                self.assertAlmostEqual(shares[0], 4.5/13.97, delta=.04)
                self.assertLess(gap, old[2])

    def test_cold_start_and_high_latency(self):
        links = [(3.02, 110), (3.99, 14)]
        old = simulate(links, 5_000_000, legacy=True)
        speed, shares, gap = simulate(links, 5_000_000, hints=False)
        self.assertGreater(speed, old[0])
        self.assertGreater(shares[0], .35)
        self.assertLess(gap, old[2])

    def test_single_stream_window_ramps_up_without_hints(self):
        speed, shares, gap = simulate([(3.78,77),(12.12,42)],5_000_000,hints=False)
        self.assertGreater(speed,.96*15.90)
        self.assertLess(gap,.055)
        self.assertAlmostEqual(shares[0],3.78/15.90,delta=.03)

    def test_retransmissions_reduce_backlog_temporarily(self):
        lane=SimpleNamespace(upload_hint=15,ping=10,retry=SimpleNamespace(retransmits=0))
        path=upload.UploadPath(lane)
        with patch.object(upload,'time',SimpleNamespace(monotonic=lambda:stamp)):
            stamp=10.
            path.refresh()
            old=path.window
            cost=path.cost(12000)
            lane.retry.retransmits=3
            path.refresh()
            self.assertLess(path.window,old)
            self.assertGreater(path.cost(12000),cost)
            stamp+=1
            path.refresh()
            self.assertEqual(path.window,old)

    def test_hint_used_once_and_flight_bounded(self):
        lane = SimpleNamespace(upload_hint=6, ping=45, ack_time=0, ack_count=0)
        path = upload.UploadPath(lane)
        path.refresh()
        self.assertEqual(path.rate, 750000)
        path.delivered(1, .05, upload.CHUNK)
        path.delivered(1.1, .1, upload.CHUNK)
        path.delivered(1.2, .2, upload.CHUNK)
        path.refresh()
        self.assertLess(path.rate, 750000)
        lane.upload_hint = 500
        path.refresh()
        self.assertEqual(path.window, upload.MAX_FLIGHT)
