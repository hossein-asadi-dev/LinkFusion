import asyncio
import ipaddress
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, AsyncMock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / sub) for sub in ('server', 'client', 'tools')]
import route_admin as routes


class RoutingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "joker-blue.json"
        self.path.write_text(json.dumps(dict(profile="blue", direct_routes_file=routes.SOURCE,
                                             direct_routes=[], full_tunnel=True, stream_ingest=True)))
        self.source = self.path.with_name(routes.SOURCE)
        self.source.write_text("185.147.179.0/24\n")
        self.before = routes.handle(dict(action="list"), self.path)

    def save(self, text, base=None):
        return routes.handle(dict(action="save", text=text, version=(base or self.before)["version"]), self.path)

    def test_reload_and_delete(self):
        policy = routes.chain.DirectRoutes(self.path)
        policy.refresh()
        address = ipaddress.ip_address("1.1.1.1")
        self.assertFalse(policy(address))
        row = self.save("1.1.1.1 # example\n1.1.1.1/32\n8.8.8.0/24")
        self.assertEqual(row["manual"], ["1.1.1.1/32", "8.8.8.0/24"])
        policy.refresh()
        self.assertTrue(policy(address))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.save("")
        self.save("", row)
        policy.refresh()
        self.assertFalse(policy(address))
        self.assertTrue(policy(ipaddress.ip_address("185.147.179.11")))
        self.assertTrue(json.loads(self.path.read_bytes())["stream_ingest"])

    def test_invalid_import_keeps_original(self):
        original = self.path.read_bytes()
        for text in ["0.0.0.0/0", "1.1.1.1\ninvalid", "1.2.3.4/24", "::1", "0.0.0.0/1\n128.0.0.0/1"]:
            with self.assertRaises(ValueError):
                self.save(text)
            self.assertEqual(self.path.read_bytes(), original)

    def test_iran_guard_and_manual_preservation(self):
        self.save("8.8.8.8")
        original = self.source.read_bytes()
        with patch.object(routes.urllib.request, "urlopen"), patch.object(routes.iran_routes, "generate") as gen:
            gen.return_value = "1.0.0.0/8\n"
            with self.assertRaises(ValueError):
                routes.handle(dict(action="update"), self.path)
            self.assertEqual(self.source.read_bytes(), original)
            gen.return_value = "185.147.178.0/24\n"
            row = routes.handle(dict(action="update"), self.path)
            self.assertEqual(row["manual"], ["8.8.8.8/32"])
            self.assertEqual(row["iran"], ["185.147.178.0/24"])

    def test_route_check(self):
        rules = routes.chain.DirectRoutes(self.path)
        rules.refresh()
        async def run():
            self.assertIn("Blocked", await routes.preview("127.0.0.1", rules, set()))
            self.assertIn("Blue", await routes.preview("8.8.8.8", rules, set()))
            with patch.object(asyncio.get_running_loop(), "getaddrinfo", new=AsyncMock(
                    return_value=[(0,0,0,0,(ip,443)) for ip in ("8.8.8.8","185.147.179.11")])):
                self.assertIn("Joker directly", await routes.preview("example.org", rules, set()))
        asyncio.run(run())
