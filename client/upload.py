"""Client-side UDP scheduling. Rates are bytes per second, times are seconds."""
import json
import math
import time

from dual import PathState


CHUNK = 12 * 1024
MAX_FLIGHT = 196608


class RateCache:
    """Local, short-lived single-link estimates. Never persist a route choice."""
    def __init__(self, path, server, adapters):
        self.path, self.server, self.adapters = path, server, adapters

    def recent(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf8'))
            if data['server'] != self.server:
                return {}
            now = time.time()
            return {name: row for name, row in data['links'].items()
                    if 0 <= now-row['time'] <= 86400 and 0 < row['up'] < 1e6}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return {}

    def seed(self, lanes):
        rates = self.recent()
        for name, lane in zip(self.adapters, lanes):
            if name in rates:
                lane.upload_hint = rates[name]['up']

    def save(self, uploads, downloads):
        from relay_profiles import write_json
        rates = self.recent()
        for j, name in enumerate(self.adapters, 1):
            if uploads.get(j, 0) > 0:
                rates[name] = dict(time=time.time(), up=uploads[j], down=downloads.get(j))
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_json(self.path, dict(server=self.server, links=rates))
        except OSError:
            pass  # A read-only profile must not break a successful test.


class UploadPath(PathState):
    def __init__(self, lane):
        super().__init__(lane)
        self.finish = 0.
        self.last_ack = None
        self.base = None
        self.trained = False
        self.last_refresh = None
        self.previous_gap = None
        self.last_retry = 0
        self.backoff_until = 0.
        self.weight = 100
        self.tokens = 0.
        self.refill = 0.
        self.reference_rate = 0.

    def refresh(self, weight=100):
        # A completed single-link probe gives the next combined transfer a
        # starting estimate. Consume each hint once, then learn from ACKs.
        hint = self.w.upload_hint
        if hint is not None:
            self.w.upload_hint = None
            self.rate = max(8192., hint * 125000)
            self.last = None
            self.trained = True
        now = time.monotonic()
        ping = self.w.ping
        if ping is not None:
            rtt = max(.001, ping * .001)
            # Follow a persistent increase without using a single queue
            # spike to inflate the in-flight window.
            elapsed = now-self.last_refresh if self.last_refresh is not None else 0
            self.base = min((self.base or rtt) + .015*elapsed, rtt)
            self.last_refresh = now
        # Keep a round trip in flight plus a short queue. Bound the backlog
        # even on fast paths so a failover can still replay it promptly.
        frame = CHUNK + 12
        rtt = self.base or .05
        # A long propagation delay consumes part of the queue budget.
        # Round up the bandwidth-delay product so a whole frame still fits.
        # A burst of retransmissions can stall the entire ordered stream.
        # Remove the extra queue on this path while it recovers.
        retry = getattr(self.w, 'retry', None)
        if retry and retry.retransmits > self.last_retry:
            self.last_retry = retry.retransmits
            self.backoff_until = now + max(.2, 3*rtt)
        extra = 0. if now < self.backoff_until else max(0., .03-rtt/2)
        budget = self.rate * (rtt + extra)
        frames = max(2, 1 + math.ceil(budget/frame)) if self.trained else 3
        self.window = min(MAX_FLIGHT, frames*frame)
        if weight < 100:
            # Pace only new frames. Anchor to the unthrottled estimate so
            # learning a lower delivery rate can't compound the reduction.
            if self.weight == 100:
                self.reference_rate = self.rate
                self.tokens = 2*frame
                self.refill = now
            target = self.reference_rate * weight / 100
            burst = max(2*frame, target*.06)
            self.tokens = min(burst, self.tokens + (now-self.refill)*target)
            self.refill = now
            self.window = min(self.window, self.flight+int(self.tokens))
        self.weight = weight

    def cost(self, n):
        rtt = self.base or .05
        # Bytes already crossing the network need not be serialized again.
        # The virtual finish time also accounts for bursts between ACKs.
        now = time.monotonic()
        queue = max(0., self.finish-now, self.flight/self.rate-rtt)
        penalty = n/self.rate if now < self.backoff_until else 0.
        return queue + n/self.rate*(100/self.weight) + rtt/2 + penalty

    def reserve(self, seq, n, now):
        if not self.flight:
            self.finish = now
            if self.last_ack is None or now-self.last_ack > .04:
                self.last = None
                self.previous_gap = None
        super().reserve(seq, n, now)
        if self.weight < 100:self.tokens -= n
        self.finish = max(now, self.finish) + n/self.rate

    def delivered(self, now, delay, n):
        gap = now-self.last_ack if self.last_ack is not None else 0
        self.last_ack = now
        self.base = min(self.base or delay, max(.001, delay))
        # With one busy stream a small window can exhaust its credit and
        # measure the wait for ACKs as low capacity. Two consistent delivery
        # intervals within a burst expose the link rate before the next RTT.
        if n >= CHUNK*.9 and gap >= .002 and now >= self.backoff_until:
            prev = self.previous_gap
            if prev and .75*prev <= gap <= 1.33*prev and self.flight:
                estimate = n/max(gap,prev)
                if not self.trained or estimate > self.rate*1.1:
                    self.rate = max(8192.,min(self.rate*1.5,estimate))
                    self.trained = True
                    self.finish = min(self.finish, now+self.flight/self.rate)
            self.previous_gap = gap
        else:
            self.previous_gap = None
        if self.last is None:
            # The first delivery predates the measurement interval.
            self.last, self.sample = now, 0
            return
        self.sample += n
        elapsed = now-self.last
        if elapsed < .10 or self.sample < 2*CHUNK:
            return
        measured = self.sample/elapsed
        # Limit the effect of bunched ACKs and react faster to a slowdown.
        ratio = min(2., max(.25, measured/self.rate))
        weight = .45 if ratio < 1 else .3
        if self.trained:
            self.rate = max(8192., self.rate * (1 + weight*(ratio-1)))
        else:
            self.rate = max(8192., min(self.rate*2, measured))
            self.trained = True
        self.last, self.sample = now, 0
        self.finish = min(self.finish, now+self.flight/self.rate)
