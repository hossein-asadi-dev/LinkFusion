import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
import game


class GameTest(unittest.IsolatedAsyncioTestCase):
    def test_window(self):
        w = game.Window()
        self.assertEqual([w.accept(n) for n in (2,1,1,2,5000,3,4999)],
                         [True,True,False,False,True,False,True])

    async def test_echo(self):
        lane = Mock()
        g = game.Game(SimpleNamespace(excluded=set()), [lane])
        try:
            p = game.HEADER.pack(b'G', b'12345678', 7, 42) + bytes.fromhex('00c000020198bd0002') + b'ok'
            g.incoming(p)
            g.incoming(p)
            await asyncio.sleep(.09)
            self.assertEqual(lane.transmit.call_count, 3)
            a,b,c = lane.transmit.call_args_list
            self.assertEqual(a,b)
            self.assertEqual(a,c)
            self.assertEqual(a.args[0][17:],p[17:])
        finally:
            g.close()

    async def test_block_private_and_dns(self):
        g = game.Game(SimpleNamespace(excluded=set()), [Mock()])
        try:
            with patch('game.socket.socket') as sock:
                for n, peer in enumerate(('7f0000010050','080808080035','0a00000101bb'),1):
                    g.incoming(game.HEADER.pack(b'G', b'12345678', n, 2) + bytes.fromhex('00'+peer+'0001ff'))
                sock.assert_not_called()
        finally:
            g.close()
