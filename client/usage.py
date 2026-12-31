"""Local tunnel traffic by adapter. Decimal MB, local calendar days."""
import csv
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path


def database():
    path = Path(os.environ["LOCALAPPDATA"]) / "LinkFusion" / "usage.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def initialize(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS limits(name TEXT PRIMARY KEY, cap INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS traffic(
            day TEXT, minute INTEGER, session TEXT, name TEXT, protocol TEXT,
            down INTEGER, up INTEGER, PRIMARY KEY(day,minute,session,name));
        CREATE INDEX IF NOT EXISTS by_session ON traffic(session);
        """)


def set_limit(path, name, mb):
    if not isinstance(mb, int) or not 0 <= mb <= 10**9:
        raise ValueError("Enter a whole number from 0 to 1,000,000,000 MB.")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT OR REPLACE INTO limits VALUES (?,?)", (name, mb * 1000000))


def snapshot(path, session="", day=None):
    day = day or datetime.now().date().isoformat()
    with closing(sqlite3.connect(path)) as db:
        db.execute("BEGIN")
        caps = dict(db.execute("SELECT name,cap FROM limits"))
        def totals(field, key):
            return {n: (d, u) for n, d, u in db.execute(
                f"SELECT name,sum(down),sum(up) FROM traffic WHERE {field}=? GROUP BY name", (key,))}
        return caps, totals("day", day), totals("session", session) if session else {}


def export(path, destination):
    with closing(sqlite3.connect(path)) as db, open(destination, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(["Local minute", "Session", "Adapter", "Protocol", "Download bytes", "Upload bytes"])
        for minute, sid, name, proto, down, up in db.execute(
                "SELECT minute,session,name,protocol,down,up FROM traffic ORDER BY minute,name"):
            if name.lstrip().startswith(("=", "+", "-", "@")):
                name = "'" + name
            writer.writerow([datetime.fromtimestamp(minute * 60).astimezone().isoformat(), sid, name, proto, down, up])


class Usage:
    def __init__(self, names, protocol, path=None, background=True):
        self.path = path or database()
        initialize(self.path)
        self.names = names
        self.protocol = protocol
        self.session = os.getenv("LINKFUSION_USAGE_SESSION") or uuid.uuid4().hex
        self.lock = threading.Lock()
        self.pending = {}
        self.stopping = threading.Event()
        self.error = None
        self.flush()
        self.worker = None
        if background:
            self.worker = threading.Thread(target=self._run, daemon=True)
            self.worker.start()

    def record(self, index, down=0, up=0):
        name = self.names[index]
        minute = int(time.time() // 60)
        with self.lock:
            pair = self.pending.setdefault((minute, name), [0, 0])
            pair[0] += down
            pair[1] += up
            self.used[name] = self.used.get(name, 0) + down + up
            if self.caps.get(name) and self.used[name] >= self.caps[name]:
                self.exhausted.add(name)

    def blocked(self, index):
        return bool(self.error or self.names[index] in self.exhausted)

    def check(self, any_blocked=False):
        if self.error:
            raise RuntimeError("Usage log unavailable: " + self.error)
        if (any if any_blocked else all)(self.blocked(i) for i in range(len(self.names))):
            raise RuntimeError("Daily data limit reached. Open Usage to review limits.")

    def flush(self):
        # Only the writer touches SQLite. Packets arriving during commit stay pending.
        with self.lock:
            batch, self.pending = self.pending, {}
        def day(minute):
            return datetime.fromtimestamp(minute * 60).date().isoformat()
        try:
            if batch:
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.executemany("""INSERT INTO traffic VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT(day,minute,session,name) DO UPDATE SET
                        down=down+excluded.down, up=up+excluded.up""",
                        [(day(m), m, self.session, n, self.protocol, d, u)
                         for (m, n), (d, u) in batch.items()])
        except sqlite3.Error:
            with self.lock:
                for key, (d, u) in batch.items():
                    pair = self.pending.setdefault(key, [0, 0])
                    pair[0] += d
                    pair[1] += u
            raise
        today = day(int(time.time() // 60))
        caps, totals, _ = snapshot(self.path, day=today)
        used = {name: sum(pair) for name, pair in totals.items()}
        with self.lock:
            for (minute, name), pair in self.pending.items():
                if day(minute) == today:
                    used[name] = used.get(name, 0) + sum(pair)
            self.caps, self.used = caps, used
            self.exhausted = {n for n, cap in caps.items() if cap and used.get(n, 0) >= cap}

    def _run(self):
        while not self.stopping.wait(0.5):
            try:
                self.flush()
            except (OSError, sqlite3.Error) as exc:
                self.error = str(exc)
                return

    def close(self):
        self.stopping.set()
        if self.worker:
            self.worker.join()
        self.flush()
