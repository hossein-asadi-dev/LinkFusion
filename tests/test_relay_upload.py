"""Loopback-only tests, including the repository's benchmark receiver."""
import asyncio
import importlib.util
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'client'), str(root/'server')]
import bench
import dual
import relay_upload
import link_test
import stability
from selection import Selector
from upload import RateCache


def lane():
    return SimpleNamespace(ack_bytes=0, ack_count=0, ack_time=0., capable=True,
                           switch_stats=lambda now:(0,0.,''), live=lambda now:True,
                           retry=SimpleNamespace(retransmits=0, pushes=0), recovered=0, redirected=0)


class DirectUpload(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.lanes = [lane(), lane()]
        self.s = Selector(2, 0, self.fail)
        self.s.up, self.s.down = (2,), (1,)
        self.events = []

    async def run_test(self, proxy, mode, size=1, matrix=False):
        server = await asyncio.start_server(proxy, '127.0.0.1', 0)
        async with server:
            self.s.port = server.sockets[0].getsockname()[1]
            with patch('network_tasks.transfer', side_effect=AssertionError('unexpected Cloudflare test')):
                await asyncio.wait_for(asyncio.to_thread(
                    relay_upload.compare, self.s, self.lanes, lambda **e:self.events.append(e), mode, size, matrix), 10)
        self.assertEqual((self.s.up, self.s.down), ((2,), (1,)))

    async def test_path_matrix_with_receiver(self):
        sizes = {}
        self.s.send=self.s.confirm
        async def proxy(reader, writer):
            await reader.readuntil(b'\r\n\r\n')
            writer.write(b'HTTP/1.1 200 OK\r\n\r\n')
            header=await reader.readexactly(5)
            size=int.from_bytes(header[1:],'big')
            data=await reader.readexactly(size)
            group=self.s.up
            self.assertEqual(self.s.down,group)
            sizes.setdefault(group,[]).append(size)
            for j in group:
                self.lanes[j-1].ack_bytes+=size//len(group)
                self.lanes[j-1].ack_count+=1
            if group==(2,) and size==1000000:
                self.lanes[1].redirected+=500
            stream=asyncio.StreamReader()
            stream.feed_data(header+data)
            stream.feed_eof()
            await bench.serve(stream,writer)
        await self.run_test(proxy,(1,4),matrix=True)
        self.assertEqual(set(sizes),{(1,),(2,),(1,2)})
        for lengths in sizes.values():
            self.assertEqual(sorted(lengths),[250000]*4+[1000000])
        rows=[e['direct'] for e in self.events if 'direct' in e]
        self.assertEqual(len(rows),6)
        self.assertEqual([(r['path'],r['streams'],r['issue']) for r in rows if r['issue']],
                         [(1,1,'Failover')])

    async def test_cancel_mid_matrix_restores_routes(self):
        self.s.send=self.s.confirm
        async def cancel(*args):
            self.s.cancel.set()
            raise InterruptedError
        with patch.object(relay_upload,'run_round',cancel):
            await asyncio.to_thread(relay_upload.compare,self.s,self.lanes,
                lambda **e:self.events.append(e),(1,4),5,True)
        self.assertEqual(self.events[-1],dict(done='Canceled'))
        self.assertEqual((self.s.up,self.s.down),((2,),(1,)))

    async def test_reject_silent_fallback(self):
        rows=[dict(mbps=n,recovered=0,switches=0,switch_ms=0) for n in (3,7)]
        row=dict(rate=10,lanes=rows)
        self.assertEqual(relay_upload.invalid_reason((1,),row),'Other link used')
        rows[1]['mbps']=0
        self.assertEqual(relay_upload.invalid_reason((1,2),row),'Missing link ACKs')

    async def test_real_receiver_and_equal_payloads(self):
        sizes = []
        requests = []
        async def proxy(reader, writer):
            requests.append(await reader.readuntil(b'\r\n\r\n'))
            writer.write(b'HTTP/1.1 200 Connection established\r\n\r\n')
            header = await reader.readexactly(5)
            size = int.from_bytes(header[1:], 'big')
            sizes.append(size)
            data = await reader.readexactly(size)
            for path, share in zip(self.lanes,(.3,.7)):
                path.ack_count += 1
                path.ack_time += .05
                path.ack_bytes += int(size*share)
            stream = asyncio.StreamReader()
            stream.feed_data(header+data)
            stream.feed_eof()
            await bench.serve(stream,writer)
        await self.run_test(proxy,(1,4))
        self.assertEqual(requests,[relay_upload.CONNECT]*5)
        self.assertEqual(sizes,[1000000]+[250000]*4)
        results = [e['direct'] for e in self.events if 'direct' in e]
        self.assertEqual([r['streams'] for r in results],[1,4])
        for r in results:
            self.assertIsNone(r['reorder'])
            self.assertAlmostEqual(r['lanes'][0]['mbps']/r['rate'],.3)
            self.assertAlmostEqual(r['lanes'][1]['ack_ms'],50)
        self.assertEqual(self.events[-1],dict(done='Complete'))

    async def test_adaptive_timeline_over_local_receiver(self):
        sizes = []
        self.s.set_adaptive(True)
        for path in self.lanes:path.wire_bytes=0

        async def proxy(reader, writer):
            self.assertEqual(await reader.readuntil(b'\r\n\r\n'),relay_upload.CONNECT)
            writer.write(b'HTTP/1.1 200 OK\r\n\r\n')
            header = await reader.readexactly(5)
            size = int.from_bytes(header[1:],'big')
            data = await reader.readexactly(size)
            sizes.append(size)
            for path, part in zip(self.lanes,(1,3)):
                path.ack_count += 1
                path.ack_time += .03*part
                path.ack_bytes += size//4*part
                path.wire_bytes += size//4*part
                path.retry.pushes += 100
                path.retry.retransmits += part if len(sizes)==1 else 0
            stream = asyncio.StreamReader()
            stream.feed_data(header+data)
            stream.feed_eof()
            await bench.serve(stream,writer)

        async with await asyncio.start_server(proxy,'127.0.0.1',0) as listener:
            self.s.port = listener.sockets[0].getsockname()[1]
            self.s.start(stability.run,self.s,self.lanes,lambda **e:self.events.append(e),1,3,True)
            await asyncio.to_thread(self.s.worker.join,8)
        self.assertFalse(self.s.worker.is_alive())
        self.assertEqual(self.events[-1],dict(done='Stopped at data limit'))
        points = [e['point'] for e in self.events if 'point' in e]
        self.assertEqual([p['size'] for p in points],sizes)
        self.assertLessEqual(sum(sizes),3_000_000)
        self.assertTrue(all(p['rate']>0 for p in points))
        for r, expected in zip(points[0]['links'],(25.,75.)):
            self.assertAlmostEqual(r['share'],expected)
        self.assertAlmostEqual(points[0]['links'][1]['ack'],90.)
        self.assertEqual([p['links'][0]['retry'] for p in points[:2]],[1.,0.])
        self.assertEqual((self.s.up, self.s.down), ((2,), (1,)))

    async def test_loopback_proxy_dispatch_and_benchmark_together(self):
        # Replace only the datagram transport with two queues. Exercise both
        # ends of the CONNECT protocol and the real session-scoped receiver.
        def endpoint(server, queue):
            spec = importlib.util.spec_from_file_location('test_mux', dual.__file__)
            mux = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mux)
            mux.server = server
            mux.lanes = [object()]
            async def send(stream, data):
                mux.counter += 1
                await queue.put((mux.counter,stream,data))
            mux.send = send
            return mux
        forward, reverse = asyncio.Queue(), asyncio.Queue()
        client = endpoint(False,forward)
        relay = endpoint(True,reverse)
        receiver = await asyncio.start_server(bench.serve,'127.0.0.1',0)
        async def route(ip, port):
            self.assertEqual((ip,port), ('127.0.0.1',19841))
            return await asyncio.open_connection(ip,receiver.sockets[0].getsockname()[1])
        relay.a = SimpleNamespace(**{**vars(asyncio),'open_connection':route})
        tasks = [asyncio.create_task(client.dispatch(reverse)),asyncio.create_task(relay.dispatch(forward))]
        try:
            async with receiver:
                with patch.dict(os.environ,LINKFUSION_BENCH='1'):
                    await self.run_test(client.client,(1,4))
                    self.assertEqual(self.events[-1], dict(done='Complete'))
                    self.assertEqual([e['direct']['reorder'] for e in self.events if 'direct' in e],[0.,0.])
                    self.assertFalse(relay.benchmarks)
        finally:
            for task in tasks:task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)

    async def test_four_flows_open_before_timing_and_optional_gap(self):
        arrivals = 0
        all_open = asyncio.Event()
        async def proxy(reader,writer):
            nonlocal arrivals
            await reader.readuntil(b'\r\n\r\n')
            arrivals += 1
            if arrivals==4:all_open.set()
            await all_open.wait()
            writer.write(b'HTTP/1.1 200 OK\r\n\r\n')
            data = await reader.readexactly(250005)
            stats = dual.Benchmark()
            stats.record(data[:4],0.)
            stats.record(data[4:],.021)
            writer.write(b'OK'+stats.trailer())
            await writer.drain()
            writer.close()
        await self.run_test(proxy,(4,))
        self.assertEqual(self.events[-2]['direct']['reorder'],21.)

    async def test_bad_ack_rejects_entire_round(self):
        async def proxy(reader,writer):
            await reader.readuntil(b'\r\n\r\n')
            writer.write(b'HTTP/1.1 200 OK\r\n\r\n')
            await reader.readexactly(250005)
            writer.write(b'NO')
            writer.close()
        await self.run_test(proxy,(4,))
        self.assertFalse(any('direct' in e for e in self.events))
        self.assertIn('acknowledge',self.events[-1]['done'])

    async def test_cancel_during_connect(self):
        async def proxy(reader,writer):
            await reader.readuntil(b'\r\n\r\n')
            self.s.cancel.set()
            await reader.read()
            writer.close()
        await self.run_test(proxy,(1,4))
        self.assertEqual(self.events[-1],dict(done='Canceled'))

    async def test_reorder_only_counts_time_waiting_for_sequence_gap(self):
        q = asyncio.Queue()
        stats = dual.Benchmark()
        flushed = asyncio.Event()
        async def drain():
            flushed.set()
        sink = SimpleNamespace(write=lambda data:None, drain=drain)
        stamps = iter((1.,1.026))
        with patch.multiple(dual,streams={2:sink},benchmarks={2:stats},
                            time=SimpleNamespace(monotonic=lambda:next(stamps))):
            q.put_nowait((2,2,b'LFv1'))
            q.put_nowait((1,2,b'U'+(4).to_bytes(4,'big')))
            task = asyncio.create_task(dual.dispatch(q))
            await asyncio.wait_for(flushed.wait(),1)
            for _ in range(50):
                if q.empty() and len(stats.prefix)==9:break
                await asyncio.sleep(.001)
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        self.assertEqual(stats.trailer(),b'LF'+(26000).to_bytes(4,'big'))
        legacy = dual.Benchmark()
        legacy.record(b'U'+(4).to_bytes(4,'big')+b'data',.5)
        self.assertFalse(legacy.trailer())


class Settings(unittest.TestCase):
    def test_isolated_commands(self):
        self.assertFalse(set(relay_upload.COMMANDS) & set(link_test.TESTS))
        self.assertEqual(len(set(relay_upload.COMMANDS.values())),12)
        for size,code in relay_upload.MATRIX.items():
            self.assertEqual(relay_upload.COMMANDS[code],((1,4),size,True))

    def test_cache_scoped_by_endpoint_name_and_age(self):
        with tempfile.TemporaryDirectory() as path:
            cache = RateCache(Path(path)/'test.json','server',['a','b'])
            cache.save({1:4.,2:9.},{1:3.,2:7.})
            lanes = [lane(),lane()]
            cache.adapters.reverse()
            cache.seed(lanes)
            self.assertEqual([p.upload_hint for p in lanes],[9.,4.])
            with patch('upload.time.time',return_value=time.time()+86401):
                self.assertEqual(cache.recent(),{})
            cache.server = 'different'
            self.assertEqual(cache.recent(),{})
            cache.path.write_text('{')
            self.assertEqual(cache.recent(),{})
