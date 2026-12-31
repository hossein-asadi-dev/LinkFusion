import csv
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))
import usage
from usage_window import state


class UsageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "usage.db"
        usage.initialize(self.path)

    def meter(self):
        return usage.Usage(["phone", "wifi"], "UDP", self.path, background=False)

    def test_limit_live_edit_and_restart(self):
        a = self.meter()
        a.record(0, down=400000, up=500000)
        usage.set_limit(self.path, "phone", 1)
        a.flush()
        self.assertEqual(state(a.caps["phone"], a.used["phone"]), "Near limit")
        a.record(0, up=100000)
        self.assertTrue(a.blocked(0))
        self.assertFalse(a.blocked(1))
        a.check()
        with self.assertRaises(RuntimeError):
            a.check(any_blocked=True)
        a.close()
        b = self.meter()
        self.assertTrue(b.blocked(0))
        usage.set_limit(self.path, "phone", 0)
        b.flush()
        self.assertFalse(b.blocked(0))
        self.assertEqual(usage.snapshot(self.path, b.session)[2], {})

    def test_concurrent_sessions_and_repeated_flush(self):
        usage.set_limit(self.path, "wifi", 1)
        a, b = self.meter(), self.meter()
        a.record(1, down=600000)
        b.record(1, up=400000)
        a.flush()
        b.flush()
        a.flush()
        self.assertTrue(a.blocked(1))
        _, day, session = usage.snapshot(self.path, a.session)
        self.assertEqual(day["wifi"], (600000, 400000))
        self.assertEqual(session["wifi"], (600000, 0))

    def test_midnight_and_csv(self):
        usage.set_limit(self.path, "phone", 1)
        with patch("usage.time.time", return_value=datetime(2026,1,1,23,59,58).timestamp()) as now:
            a = self.meter()
            a.record(0, up=1000000)
            a.flush()
            self.assertTrue(a.blocked(0))
            now.return_value += 4
            a.flush()
            self.assertFalse(a.blocked(0))
            a.record(0, down=123)
            a.record(0, up=321)
            a.close()
        out = self.path.with_suffix(".csv")
        usage.export(self.path, out)
        with out.open(encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[2][-2:], ["123", "321"])
        self.assertEqual(usage.snapshot(self.path, a.session, "2026-01-02")[1]["phone"], (123,321))

    def test_every_link_blocked(self):
        for name in ("phone", "wifi"):
            usage.set_limit(self.path, name, 1)
        a = self.meter()
        for j in range(2):
            a.record(j, down=1000001)
        with self.assertRaisesRegex(RuntimeError, "Daily"):
            a.check()
