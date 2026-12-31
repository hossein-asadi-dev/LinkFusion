import asyncio
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import AsyncMock, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / sub) for sub in ('server', 'client')]
import full_transport as ft
from split_dns import SplitDNS, question


def query(name):
    return (bytes.fromhex('020301000001000000000000') +
            b''.join(bytes([len(c)]) + c.encode() for c in name.split('.')) +
            b'\0\0\1\0\1')


class SplitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.policy = SplitDNS(dict(resolver='217.218.127.127', suffixes=['ir','aparat.com']))

    async def test_boundaries(self):
        for name in ('foo.ir','APARAT.COM','www.aparat.com'):
            self.assertTrue(self.policy.domestic(question(query(name))[0]))
        for name in ('notaparat.com','aparat.com.example.net','foo.ir.example.net','ir.com'):
            self.assertFalse(self.policy.domestic(question(query(name))[0]))
        for invalid in (b'', bytes(17), query('ir')[:12]+b'\xc0\x0c\0\1\0\1'):
            self.assertIsNone(await self.policy.answer(invalid, AsyncMock()))

    async def test_failure_does_not_mix_resolvers(self):
        self.policy.local = AsyncMock(side_effect=TimeoutError)
        upstream = AsyncMock(side_effect=ConnectionRefusedError)
        self.assertEqual((await self.policy.answer(query('www.youtube.com'),upstream))[3]&15,2)
        self.policy.local.assert_not_called()
        self.assertEqual((await self.policy.answer(query('aparat.com'),upstream))[3]&15,2)
        upstream.assert_awaited_once()

    async def test_same_stream_survives_blue_failure(self):
        stream = ft.DatagramStream()
        recv = asyncio.Queue()
        rules = Mock(split_dns=self.policy)
        upstream = AsyncMock(side_effect=FileNotFoundError)
        task = asyncio.create_task(stream.serve(recv.put, set(), upstream, rules))
        stream.write(b'\1'+ft.encode_peer('1.1.1.1',53))
        local = query('www.aparat.com')
        self.policy.local = AsyncMock(return_value=local[:2]+b'\x81\x80'+local[4:])
        try:
            for data, code in [(query('example.com'),2),(local,0)]:
                stream.write(struct.pack('!H',len(data))+data)
                frame = await asyncio.wait_for(recv.get(),1)
                self.assertEqual(frame[5]&15,code)
                self.assertFalse(task.done())
        finally:
            stream.close()
            with self.assertRaises(asyncio.IncompleteReadError):
                await task
