"""Shared usage counters for the restricted UDP and MPTCP relay processes."""
from contextlib import contextmanager
from datetime import date, datetime, time as midnight, timezone, timedelta
import json
import os
from pathlib import Path
import struct
import time

# One root-created record per user, preserved across rotations and restarts.
# Authenticated tunnel bytes up/down, last received UTC second on UDP/MPTCP,
# and the quota at which a packet would have exceeded the remaining budget.
RECORD = struct.Struct('<5Q')
HOME = Path('/opt/linkfusion')
ONLINE_TTL = 20


def link_limit(value):
    if type(value) is not int or not 1 <= value <= 8:
        raise ValueError('Max links must be an integer from 1 to 8')
    return value


def slot(stream, index, acquire):
    # Byte-range locks past EOF leave the usage record unchanged. Each relay
    # process handles one session. The OS releases its slots even on a crash.
    offset = RECORD.size + index
    try:
        if os.name == 'nt':
            import msvcrt
            stream.seek(offset)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK if acquire else msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            flags = fcntl.LOCK_EX | fcntl.LOCK_NB if acquire else fcntl.LOCK_UN
            fcntl.lockf(stream, flags, 1, offset)
    except (BlockingIOError, PermissionError):
        if not acquire:
            raise
        return False
    return True


def deadline(day):
    if not day:
        return 0
    return int(datetime.combine(date.fromisoformat(day) + timedelta(days=1),
                                midnight.min, tzinfo=timezone.utc).timestamp())


@contextmanager
def locked(stream):
    if os.name == 'posix':
        import fcntl
        fcntl.flock(stream, fcntl.LOCK_EX)
    try:
        stream.seek(0)
        yield list(RECORD.unpack(stream.read(RECORD.size)))
    finally:
        if os.name == 'posix':
            fcntl.flock(stream, fcntl.LOCK_UN)


def write(stream, record):
    stream.seek(0)
    if stream.write(RECORD.pack(*record)) != RECORD.size:
        raise OSError('Incomplete usage record')


def exhausted(record, limit):
    return limit and (sum(record[:2]) >= limit or record[4] == limit)


def usage(home, user, limit):
    with (home/'usage'/user).open('rb', buffering=0) as stream, locked(stream) as record:
        now = time.time()
        online = [name for name, last in zip(('UDP', 'MPTCP'), record[2:4])
                  if 0 <= now - last < ONLINE_TTL]
        return dict(upload=record[0], download=record[1], online=online,
                    capped=bool(exhausted(record, limit)))


class Meter:
    def __init__(self, identity, transport, home=HOME):
        self.home = home
        self.identity = identity
        self.index = {'UDP': 2, 'MPTCP': 3}[transport]
        matches = [user for user, row in self.users().items() if row['id'] == identity]
        if len(matches) != 1:
            raise PermissionError('Unregistered relay identity')
        self.user = matches[0]
        self.stream = (home/'usage'/self.user).open('r+b', buffering=0)
        self.blocked = False
        self.active = False
        self.slots = set()
        if not self.refresh():
            self.close()
            raise PermissionError('Relay access disabled or limit reached')

    def users(self):
        return json.loads((self.home/'users.json').read_text(encoding='ascii'))

    def claim(self, count):
        if self.blocked or not 1 <= count <= self.max_links:
            return False
        if count <= len(self.slots):
            return True
        with locked(self.stream):
            return self._reserve(count)

    def _reserve(self, count):
        acquired = set()
        for i in range(self.max_links):
            if i not in self.slots and slot(self.stream, i, True):
                acquired.add(i)
                if len(self.slots) + len(acquired) == count:
                    self.slots.update(acquired)
                    return True
        for i in acquired:
            slot(self.stream, i, False)
        return False

    def refresh(self):
        if self.blocked:
            return False
        try:
            row = self.users()[self.user]
            self.until = deadline(row['expires'])
            self.limit = row['limit']
            self.max_links = link_limit(row.get('max_links', 8))
            with locked(self.stream) as record:
                # Move into free lower slots when a limit is reduced, if possible.
                count = len(self.slots)
                for i in tuple(self.slots):
                    if i >= self.max_links:
                        slot(self.stream, i, False)
                        self.slots.remove(i)
                if count > len(self.slots) and not self._reserve(count):
                    self.blocked = True
                    return False
                return (not row['revoked'] and self.identity == row['id'] and
                        (not self.until or time.time() < self.until) and
                        not exhausted(record, self.limit))
        except (OSError, KeyError, ValueError, TypeError, struct.error):
            return False

    def charge(self, size, *, upload):
        """Reserve a full datagram before forwarding. Both transports share one budget."""
        if self.blocked:
            return False
        now = int(time.time())
        try:
            with locked(self.stream) as record:
                if self.until and now >= self.until:
                    self.blocked = True
                    return False
                if self.limit and (exhausted(record, self.limit) or sum(record[:2])+size > self.limit):
                    record[4] = self.limit
                    self.blocked = True
                else:
                    record[4] = 0
                    record[0 if upload else 1] += size
                    if upload:
                        record[self.index] = now
                        self.active = True
                write(self.stream, record)
        except (OSError, ValueError, struct.error):
            self.blocked = True
        return not self.blocked

    def close(self):
        if self.stream.closed:
            return
        try:
            if self.active:
                with locked(self.stream) as record:
                    record[self.index] = 0
                    write(self.stream, record)
        except (OSError, ValueError, struct.error):
            pass
        finally:
            self.stream.close()
