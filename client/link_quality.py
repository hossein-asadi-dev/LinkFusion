from collections import defaultdict, deque
from statistics import median
from threading import Lock


class Quality:
    def __init__(self):
        self.lock = Lock()
        self.samples = defaultdict(lambda: deque(maxlen=80))
        self.held = {}
        self.good = defaultdict(int)
        self.next_check = 0
        self.routes = {}

    def sent(self, j, stamp):
        with self.lock:
            self.samples[j].append([stamp, None])

    def echo(self, j, stamp, now):
        with self.lock:
            for sample in reversed(self.samples[j]):
                if sample[0] == stamp:
                    sample[1] = now - stamp
                    break

    def update(self, now, live):
        if now < self.next_check:
            return
        self.next_check = now + 1
        scores = {}
        with self.lock:
            for j, history in self.samples.items():
                window = [r for t, r in history if .55 <= now-t < 2.05]
                replies = [r for r in window if r is not None and r <= .55]
                loss = 1 - len(replies)/max(1, len(window))
                delay = median(replies) if replies else 1
                scores[j] = delay + loss
                if j not in live or (len(window) >= 6 and (loss >= .2 or delay > .32)):
                    self.held[j] = now + 3
                    self.good[j] = 0
                elif j in self.held:
                    healthy = len(window) >= 6 and loss < .1 and delay < .26
                    self.good[j] = self.good[j]+1 if healthy else 0
                    if now >= self.held[j] and self.good[j] >= 3:
                        del self.held[j]
        candidates = set(live) - self.held.keys()
        best = min(candidates or live, key=lambda j: scores.get(j, 2), default=None)
        self.routes = {j: best for j in self.held if best and j != best}


def ack_only(b):
    if len(b) < 40 or b[9] != 6:
        return False
    offset = (b[0] & 15)*4
    return (offset+20 <= len(b) and b[offset+13] == 16 and
            offset + (b[offset+12] >> 4)*4 == int.from_bytes(b[2:4], 'big'))


def upload_routes(rates, live, fallback, chosen=()):
    # A probe measures end-to-end goodput. Never discard the last usable path.
    eligible = {j: rates[j] for j in live if j not in fallback and rates.get(j, 0) > 0}
    if not eligible:
        return fallback
    available = eligible.keys() & set(chosen)
    best = max(available or eligible, key=eligible.get)
    if available:
        return {j: best for j in live if j not in available}
    return {j: best for j in live if j != best and
            (j in fallback or rates.get(j, eligible[best]) < .45 * eligible[best])}
