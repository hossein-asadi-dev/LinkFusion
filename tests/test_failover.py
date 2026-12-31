import asyncio
import importlib.util
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
import dual
from upload import UploadPath, CHUNK
from selection import Selector


def endpoint():
    spec = importlib.util.spec_from_file_location('test_peer', Path(dual.__file__).with_name('udp.py'))
    peer = importlib.util.module_from_spec(spec)
    with patch.object(dual, 'server', True):
        spec.loader.exec_module(peer)
    peer.paths = [peer.Lane(i) for i in range(2)]
    return peer


class Wire:
    def __init__(self, remote):
        self.remote = remote
        self.queue = []

    def sendto(self, data, addr):
        self.queue.append((data, addr))

    def deliver(self):
        for data, addr in self.queue:
            self.remote.datagram_received(data, addr)
        self.queue.clear()


class Failover(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.left, self.right = endpoint(), endpoint()
        self.left.server = False
        for src, dst in [(self.left,self.right),(self.right,self.left)]:
            src.tx = dst.rx = src.AESGCM(os.urandom(32))
            for lane in src.paths:
                lane.addr = ('127.0.0.1',10000+lane.j)
                lane.t = Wire(dst.Receiver())
        self.t = 0

    def advance(self, ms):
        for _ in range(ms//10):
            for peer in (self.left,self.right):
                for lane in peer.paths:
                    lane.k.update(self.t)
                    lane.t.deliver()
            self.t += 10

    async def test_daily_cap_stops_physical_udp_and_redirects(self):
        import tempfile
        import usage
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "usage.db"
            usage.initialize(db)
            usage.set_limit(db, "phone", 1)
            meter = self.left.usage = usage.Usage(["phone", "wifi"], "UDP", db, background=False)
            phone, wifi = self.left.paths
            phone.capable = wifi.capable = True
            meter.record(0, up=999941)
            self.right.paths[0].transmit(b"abc")
            self.right.paths[0].t.deliver()
            self.assertTrue(meter.blocked(0))
            phone.transmit(b"blocked")
            self.assertFalse(phone.t.queue)
            self.assertIs(phone.alternate_path(time.monotonic()), wifi)
            wifi.transmit(b"abc")
            meter.close()
            self.assertEqual(usage.snapshot(db)[1], {"phone": (59, 999941), "wifi": (0, 59)})

    async def test_authenticated_wire_bytes_include_headers_once(self):
        lane = self.left.paths[0]
        lane.transmit(b'abc')
        self.assertEqual(lane.wire_bytes,3+12+16+28)
        lane.t.deliver()
        self.assertEqual(self.right.paths[0].wire_bytes,lane.wire_bytes)
        self.assertEqual(self.right.paths[1].wire_bytes,0)

    async def test_only_live_upload_path_immediately_bypasses_weight(self):
        paths = [UploadPath(lane) for lane in self.left.paths]
        selector = self.left.selector = Selector(2, 18765, self.fail)
        selector.set_adaptive(True)
        selector.retry_policy.weights = {1:55}
        with patch.object(dual,'paths',paths):
            self.assertEqual(self.left.eligible(),paths)
            self.assertEqual(paths[0].weight,55)
            paths[1].w.last = time.monotonic()-15
            self.assertEqual(self.left.eligible(),paths[:1])
            self.assertEqual(paths[0].weight,100)

    async def test_adaptive_pick_keeps_existing_kcp_stream_open(self):
        loop = asyncio.get_running_loop()
        lane = self.right.paths[1]
        reader = self.left.paths[1].r
        def send(message):
            for path in self.left.paths:
                loop.call_soon_threadsafe(path.k.enqueue, message)
        selector = self.left.selector = Selector(2, 18765, send)
        selector.set_adaptive(True)
        lane.write(b'before')
        self.advance(100)
        for second in range(5):
            selector.observe(second, (.1, 5), (4, .1), {1, 2}, set())
        lane.write(b'during')
        for _ in range(50):
            await asyncio.sleep(.002)
            self.advance(20)
            if not selector.switch.is_alive():
                break
        self.assertEqual(selector.up, (1,))
        self.assertEqual(selector.down, (2,))
        self.assertEqual(self.right.selected, (2,))
        lane.write(b'after')
        self.advance(100)
        self.assertEqual(await asyncio.wait_for(reader.readexactly(17), 1), b'beforeduringafter')

    async def test_upload_scheduler_delivers_all_frames_and_reclaims_credit(self):
        paths = [UploadPath(lane) for lane in self.left.paths]
        for path, speed, ping in zip(paths, (4.5, 9.47), (45, 6)):
            path.w.upload_hint, path.w.ping = speed, ping
        receiver = asyncio.Queue()
        payload = os.urandom(CHUNK * 22 + 41)
        async def submit():
            for offset in range(0, len(payload), CHUNK):
                await dual.send(1, payload[offset:offset+CHUNK])
        with patch.multiple(dual, paths=paths, allowed=self.left.eligible, counter=0,
                            credit=asyncio.Event()):
            tasks = [asyncio.create_task(dual.receive(lane.r, receiver, dual.PathState(lane)))
                     for lane in self.right.paths]
            tasks.extend(asyncio.create_task(dual.receive(p.w.r, receiver, p)) for p in paths)
            sender = asyncio.create_task(submit())
            try:
                for _ in range(150):
                    await asyncio.sleep(0)
                    self.advance(10)
                    if sender.done() and not any(p.flight for p in paths):
                        break
                self.assertTrue(sender.done())
                await sender
                self.assertTrue(all(not p.sent and p.w.ack_count > 0 for p in paths))
                frames = sorted(receiver.get_nowait() for _ in range(receiver.qsize()))
                self.assertEqual(b''.join(data for _, _, data in frames), payload)
            finally:
                for task in [sender, *tasks]:
                    task.cancel()
                await asyncio.gather(sender, *tasks, return_exceptions=True)

    async def test_lost_segments_move_to_live_carrier_in_order(self):
        for p in self.left.paths:
            p.k.enqueue(b'P')
            p.k.enqueue(self.left.FAILOVER)
        self.advance(100)
        for peer in (self.left,self.right):
            self.assertTrue(all(p.capable for p in peer.paths))
        # Drop a burst after KCP has already scheduled the original frames.
        self.right.paths[1].drop_until = time.monotonic()+14
        payload = os.urandom(32768)
        self.left.paths[1].write(payload)
        self.advance(100)
        self.assertEqual(self.right.paths[1].payload[0],0)
        for peer in (self.left,self.right):
            peer.paths[1].echo = time.monotonic()-2
        self.left.paths[1].write(b'end')
        self.advance(2000)
        self.assertEqual(await asyncio.wait_for(self.right.paths[1].r.readexactly(len(payload)+3),1),payload+b'end')
        self.assertGreater(self.right.paths[0].recovered,0)
        self.assertFalse(self.right.paths[1].live(time.monotonic()))
        self.assertEqual(self.left.paths[1].k.get_outbound_packets(),0)
        self.assertEqual(self.right.paths[1].payload[0],len(payload)+3)
        self.right.paths[1].drop_until = 0
        for peer in (self.left,self.right):
            peer.paths[1].transmit(b'?'+peer.struct.pack('!d',time.monotonic()))
        self.advance(100)
        self.assertTrue(all(p.paths[1].live(time.monotonic()) for p in (self.left,self.right)))

    async def test_legacy_peer_stays_on_original_carrier(self):
        p = self.left.paths[1]
        p.echo = time.monotonic()-10
        p.write(b'legacy')
        self.advance(300)
        self.assertEqual(self.right.paths[1].payload[0],6)
        self.assertEqual(self.right.paths[0].recovered,0)

    async def test_jitter_grace_and_bounded_silent_loss(self):
        path=self.left.paths[0]
        path.capable=True
        now=time.monotonic()
        path.echoed(now-.045,now)
        now+=.30
        path.echoed(now-.235,now)
        path.last=now
        self.assertTrue(path.live(now+.21))
        self.assertFalse(path.live(now+.36))
        self.assertEqual(path.stale_reason(now+.36),'silent')
        path.last=now+.58
        self.assertTrue(path.live(now+.6))
        self.assertEqual(path.stale_reason(now+.66),'no round trip')

    async def test_delayed_echo_cannot_end_failover(self):
        path,carrier=self.left.paths
        now=time.monotonic()
        path.echo=path.last=now-.3
        path.redirect(carrier,b'data',now)
        path.redirect(carrier,b'data',now+.01)
        path.echoed(now-.05,now+.03)
        self.assertFalse(path.live(now+.03))
        path.echoed(now+.1,now+.15)
        self.assertTrue(path.live(now+.15))
        events,seconds,reason=path.switch_stats(now+.3)
        self.assertEqual((events,reason),(1,'silent'))
        self.assertAlmostEqual(seconds,.15)

    async def test_fast_repair_precedes_kcp_timer_and_rearms(self):
        for peer in (self.left,self.right):
            for lane in peer.paths:
                lane.capable=True
                lane.echo=time.monotonic()
        sender = self.left.paths[1]
        receiver = self.right.paths[1]
        for payload in (b'first', b'second'):
            receiver.drop_until=time.monotonic()+1
            sender.write(payload)
            self.advance(30)
            self.assertTrue(sender.retry.pending)
            now=time.monotonic()
            sender.echo=sender.last=now-.21
            sender.repair(now)
            # No KCP update between the simulated failure and delivery.
            self.left.paths[0].t.deliver()
            self.assertEqual(await asyncio.wait_for(receiver.r.readexactly(len(payload)),1),payload)
            receiver.drop_until=0
            sender.transmit(b'?'+self.left.struct.pack('!d',time.monotonic()))
            self.advance(100)
            self.assertEqual(sender.retry.rounds,0)
            self.assertFalse(sender.retry.pending)

    async def test_bundled_acks_wrap_and_retry_limits(self):
        udp=self.left
        retry=udp.RetryWindow()
        def segment(sn,cmd=81,una=0):
            return udp.KCP_HEADER.pack(1,cmd,0,100,0,sn,una,1)+b'x'
        retry.observe(b''.join(segment(i) for i in [0xfffffffe,0xffffffff,*range(12)]),True)
        retry.observe(segment(1),True)
        self.assertEqual(retry.retransmits,1)
        retry.observe(segment(3,82,1)+segment(6,82,1),False)
        self.assertEqual(list(retry.pending),[1,2,4,5,7,8,9,10,11])
        sent=[]
        retry.retry(0,sent.append)
        self.assertEqual(len(sent),6)
        retry.observe(segment(9,82,1),False)
        retry.retry(.01,sent.append)
        self.assertEqual(sent[-2:],[segment(10),segment(11)])
        retry.retry(.02,sent.append)
        self.assertEqual(len(sent),8)
        for t in (1,2,3,4):retry.retry(t,sent.append)
        self.assertEqual(len(sent),16)
        self.assertEqual((retry.retransmits,retry.pushes),(1,15))
        for i in range(udp.WINDOW*2):retry.observe(segment(i),True)
        self.assertEqual(len(retry.pending),udp.WINDOW)
