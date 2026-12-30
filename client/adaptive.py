"""Passive route decisions for one direction, sampled once per second."""
from collections import deque
from statistics import median


class RetryWeights:
    """Relative upload weights based on interval KCP counts, never link liveness."""
    def __init__(self):
        self.window = deque(maxlen=5)
        self.weights = {}
        self.changed = {}
        self.note = ''

    def observe(self, now, group, counts, healthy):
        # A rate computed from a handful of control packets is too noisy.
        self.window.append(counts)
        evidence = {}
        for j in group:
            samples = [row[j-1] for row in self.window if row[j-1][0] >= 32]
            sent = sum(n for n, _ in samples)
            if len(samples) >= 3 and sent >= 200:
                pct = 100*sum(r for _, r in samples)/sent
                repeated = sum(100*r >= 2*n for n,r in samples[-3:]) >= 2
                evidence[j] = pct, repeated
        clean = {j for j,(pct,_) in evidence.items() if pct <= 1.5 and j in healthy
                 and j not in self.weights}
        self.note = ('Waiting for enough KCP data on two links' if len(evidence)<2 else
                     'No low-retry alternative' if not clean else
                     'No sustained retry imbalance')
        decisions = []
        for j in group:
            old = self.weights.get(j,100)
            pct, repeated = evidence.get(j,(None,False))
            other = clean - {j}
            if pct is not None and pct >= 3 and repeated and other and counts[j-1][0]>=32:
                weight = max(55,old-15)
                best = min(evidence[k][0] for k in other)
                reason = f'KCP retries {pct:.2f}% over {len(self.window)} intervals, alternative {best:.2f}%'
                self.note = 'Persistent KCP retries · at minimum weight' if weight==old else 'Persistent KCP retries'
            elif old<100 and (pct is None or pct <= 1.5 or not other):
                weight = min(100,old+15)
                reason = ('Insufficient recent sends' if pct is None else
                          f'KCP retries down to {pct:.2f}%' if pct <= 1.5 else 'No low-retry alternative')
            else:
                if old<100:self.note = 'Holding reduced weight until retries settle'
                elif pct is not None and pct>=3 and other and not repeated:
                    self.note = f'KCP retries {pct:.2f}% · isolated spike, waiting for confirmation'
                continue
            if weight==old:continue
            if now-self.changed.get(j,-100)<3:
                self.note = 'Waiting between weight changes'
                continue
            self.changed[j] = now
            if weight==100:self.weights.pop(j,None)
            else:self.weights[j] = weight
            decisions.append((j,weight,reason))
        return decisions


class Direction:
    def __init__(self):
        self.window = deque(maxlen=5)
        self.trial_rates = []
        self.peak = 0
        self.trial = None
        self.next_change = 0
        self.last_tried = {}
        self.started = None
        self.reason = 'Waiting for sustained traffic'

    def observe(self, now, group, rates, live, unhealthy, singles, baseline):
        """Return a new group or None. Never generate traffic to measure capacity."""
        active = set(group)
        if self.started is None:
            self.started = now
        healthy = live - unhealthy
        total = sum(rates[j-1] for j in group)
        if self.trial:
            previous, before, start = self.trial
            # Discard the interval straddling a switch. Use the next three.
            if now-start < 1.5:
                return
            added = active - set(previous)
            if active <= live and total >= .2 and not added & unhealthy:
                # Don't credit a paused link for a speed recovery elsewhere.
                useful = all(rates[j-1] >= .08 * total for j in added)
                self.trial_rates.append(total if useful else 0)
                if len(self.trial_rates) < 3 and now-start < 6:
                    return
            # Adding a link must pay for itself. Removing a bad link should
            # preserve throughput. Roll back inconclusive trials, even at idle.
            threshold = before * (1.15 if added else .95)
            keep = len(self.trial_rates) >= 3 and median(self.trial_rates) >= threshold
            self.reason = (f'Trial median {median(self.trial_rates):.2f} Mbps, required {threshold:.2f} Mbps'
                           if len(self.trial_rates)>=3 else 'Too few valid measurements during trial')
            self.trial = None
            self.next_change = now + 20
            if keep:
                self.peak = median(self.trial_rates)
            self.trial_rates.clear()
            return None if keep else previous

        # A dead path is already handled by transport failover. Do not learn
        # from those samples or from an idle connection.
        if not active <= live or total < .2 or len(live) < 2:
            self.window.clear()
            self.reason = 'Waiting for two live links and sustained traffic'
            return
        self.window.append((total, rates, unhealthy))
        if len(self.window) < self.window.maxlen:
            self.reason = f'Collecting traffic samples ({len(self.window)}/5)'
            return
        speed = median(row[0] for row in self.window)
        self.peak = max(speed, self.peak * .995)
        if now < self.next_change:
            self.reason = 'Route change cooldown'
            return
        reference = max(baseline or 0, self.peak)
        slow = speed < .65 * reference
        def poor(j):
            return sum(j in bad for _, _, bad in self.window) >= 4
        def share(j):
            return median(row[j-1]/value for value, row, _ in self.window)

        # Require sustained evidence in this direction. A high ping by itself
        # during a busy transfer is not a reason to drop a productive link.
        weak = [j for j in group if (active-{j}) & healthy and
                (share(j) < .08 or (share(j) < .35 and (poor(j) or slow)))]
        if weak:
            j = min(weak, key=share)
            candidate = active - {j}
            cause = ('very low contribution' if share(j)<.08 else
                     'poor probe quality' if poor(j) else f'speed below 65% of {reference:.2f} Mbps')
            self.reason = f'Link {j} share {share(j):.1%} · {cause}'
        else:
            # Reconsider a paused path under load, at most once per minute
            # per path. Prefer a known fast path that hasn't just been tried.
            available = [j for j in healthy-active
                         if now-self.last_tried.get(j, -1000) >= 60
                         and not any(j in bad for _, _, bad in self.window)]
            self.reason = 'No sustained reason to switch routes'
            if not available or not (slow or any(poor(j) for j in group)
                                     or (now-self.started >= 60 and speed >= .85 * reference)):
                return
            j = min(available, key=lambda k: (self.last_tried.get(k, -1000), -singles.get(k, 0), k))
            candidate = {j} if len(group) == 1 and poor(group[0]) else active | {j}
            self.reason = ('Throughput below 65% of reference' if slow else
                           'Poor probe quality' if any(poor(k) for k in group) else 'Periodic check of a paused link')
        self.last_tried[j] = now
        self.trial = group, speed, now
        self.window.clear()
        return tuple(sorted(candidate))
