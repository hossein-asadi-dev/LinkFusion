"""Independent, session-scoped upload and download policy for LinkFusion."""
import itertools
import json
from collections import deque
from contextlib import contextmanager
from statistics import median
import struct
import threading
import time
import network_tasks
from adaptive import Direction, RetryWeights

PROBE_BYTES = 1_000_000
TWO_LINK_ORDER = ((1,), (2,), (1, 2), (2,), (1,), (1, 2))


def probe_mb(count):
    if count < 2:
        return 0
    candidates = (2**count - 1) if count <= 4 else (2*count - 1)
    return candidates * 2 * (2 if count == 2 else 1) * PROBE_BYTES // 1_000_000


def winner(samples):
    """Prefer complete measurements, then throughput, then fewer links."""
    valid = [group for group, values in samples.items() if values]
    if not valid:
        raise RuntimeError('No completed link samples')
    return max(valid, key=lambda g: (len(samples[g]), median(samples[g]), -len(g)))


def counters(lanes, upload):
    return [lane.payload[upload] for lane in lanes]


def used_group(before, after, group, size):
    """Reject measurements carried by fallback links instead of the candidate."""
    used = [after[j-1]-before[j-1] for j in group]
    return sum(used) >= size and min(used) > 1024


def groups(ids, rates):
    ranked = tuple(sorted(ids, key=lambda i: rates.get(i, 0), reverse=True))
    if len(ids) <= 4:
        for n in range(2, len(ids)+1):
            yield from itertools.combinations(ranked, n)
    else:
        # Keep the cost linear for larger installations.
        for n in range(2, len(ids)+1):
            yield ranked[:n]


class Selector:
    def __init__(self, count, port, send, lanes=None):
        self.ids = tuple(range(1, count+1))
        self.port = port
        self.proxy = f'http://127.0.0.1:{port}'
        self.send = send
        self.lanes = lanes
        self.cache = None
        self.up = self.down = ()
        self.samples = ({}, {})
        self.combined = (None, None)
        self.adaptive = False
        self.policies = Direction(), Direction()
        self.control = threading.Lock()
        self.switch = None
        self.testing = None
        self.upload_events = None
        self.ignore_upload = False
        self.retry_policy = RetryWeights()
        self.serial = 0
        self.pending = None
        self.ack = threading.Event()
        self.cancel = threading.Event()
        self.attempt = 0
        self.decision = threading.Event()
        self.worker = None
        self.error = ''

    def confirm(self, message):
        if message == self.pending:
            self.ack.set()

    def download(self, group):
        self.serial += 1
        self.ack.clear()
        self.pending = b'pick' + struct.pack('!Q', self.serial) + bytes(group)
        for _ in range(6):
            self.send(self.pending)
            if self.ack.wait(.45):
                self.down = group
                return
        raise RuntimeError('No relay confirmation')

    def finish(self, commit=False):
        if not self.decision.is_set():
            if not commit:
                self.cancel.set()
            self.decision.set()

    def report(self, event, *args):
        print('selection', self.attempt, event, *args, flush=True)

    def _end_trials(self):
        # Called on the command thread, never the loop processing relay ACKs.
        if self.switch:
            self.switch.join()
        down, up = self.policies
        if up.trial:
            self.up = up.trial[0]
        if down.trial:
            self._switch_download(down.trial[0])
        self.policies = Direction(), Direction()
        self.retry_policy = RetryWeights()

    def set_adaptive(self, enabled):
        with self.control:
            self._end_trials()
            self.adaptive = enabled and len(self.ids) > 1
            if self.upload_events is not None:
                self.upload_events.append((time.monotonic(), 'Enabled' if self.adaptive else 'Disabled',
                                           self.up, 'Adaptive links setting changed'))

    def start(self, target=None, *args):
        # Starts are serialized on the command thread. A finishing upload test
        # needs the control lock to restore its route before it can exit.
        if self.worker and self.worker.is_alive():
            self.finish()
            self.worker.join()
        with self.control:
            self._end_trials()
            self.cancel = threading.Event()
            self.decision = threading.Event()
            if target is None:
                self.attempt += 1
                target, args = self.run, (True,)
            self.worker = threading.Thread(target=target, args=args, daemon=True)
            self.worker.start()

    @contextmanager
    def stability_uploads(self, adaptive):
        with self.control:
            if adaptive and (not self.adaptive or len(self.ids)!=2):
                raise ValueError('Enable Adaptive links with two connected adapters first.')
            old = self.up
            self.up = self.ids
            self.retry_policy = RetryWeights()
            self.upload_events = deque() if adaptive else None
        try:
            yield self.upload_events
        finally:
            with self.control:
                self.up = old
                self.upload_events = None
                self.ignore_upload = False
                self.retry_policy = RetryWeights()
                self.policies = self.policies[0], Direction()

    def upload_note(self):
        if not self.adaptive:return 'Adaptive links disabled'
        if self.ignore_upload:return 'Small upload excluded from decisions'
        policy = self.policies[1]
        if policy.trial:return 'Evaluating the trial route'
        return ' · '.join(filter(None,(policy.reason,self.retry_policy.note)))

    def _switch_download(self, group):
        old = self.down
        try:
            self.download(group)
        except (RuntimeError, OSError):
            # A lost confirmation does not mean the relay ignored the pick.
            # Send a newer revision to restore the prior policy.
            self.policies = Direction(), self.policies[1]
            try:
                self.download(old)
            except (RuntimeError, OSError):
                self.adaptive = False
                print('adaptive-error Relay did not confirm route change', flush=True)

    def observe(self, now, down, up, live, unhealthy, retries=None):
        # Called from the transport reporting loop. Never wait for a relay
        # acknowledgement on that thread (it also processes UDP replies).
        if not self.adaptive or not self.control.acquire(blocking=False):
            return
        try:
            if (not self.adaptive or (self.upload_events is None and self.worker and self.worker.is_alive())
                    or (self.switch and self.switch.is_alive())):
                return
            us, ds = self.samples
            for i, (group, rates, singles) in enumerate(((self.down, down, ds), (self.up, up, us))):
                if self.upload_events is not None and not i:
                    continue
                if i and self.ignore_upload:continue
                group = group or self.ids
                baseline = (self.combined[i] if len(group) == len(self.ids)
                            else singles.get(group[0]) if len(group) == 1 else None)
                policy = self.policies[i]
                trial = policy.trial
                candidate = policy.observe(now, group, rates, live, unhealthy, singles, baseline)
                if self.upload_events is not None and trial != policy.trial:
                    action = 'Trial' if policy.trial else ('Reverted' if candidate else 'Kept')
                    self.upload_events.append((now, action, candidate or group, policy.reason))
                if i and retries is not None:
                    # Do not carry a penalty across route trials or a failed path.
                    if trial or policy.trial or len(group)<2 or not set(group)<=live:
                        self.retry_policy = RetryWeights()
                    else:
                        changes = self.retry_policy.observe(now,group,retries,live-unhealthy)
                        if self.upload_events is not None:
                            for j,weight,reason in changes:
                                self.upload_events.append((now, f'Weight {weight}%', (j,), reason))
                if candidate is None:
                    continue
                if i:
                    self.up = candidate
                else:
                    self.switch = threading.Thread(target=self._switch_download, args=(candidate,), daemon=True)
                    self.switch.start()
        finally:
            self.control.release()

    def choose(self, upload):
        label = 'Upload' if upload else 'Download'
        rates = {}
        scores = {}
        singles = ((j,) for j in self.ids)
        candidates = itertools.chain(singles, groups(self.ids, rates))
        if len(self.ids) == 2:
            candidates = TWO_LINK_ORDER
        for group in candidates:
            if self.cancel.is_set():
                raise InterruptedError()
            self.report('testing',label,'+'.join(map(str,group)))
            if upload:
                self.up = group
            else:
                self.download(group)
            self.testing = (upload, group)
            if self.cancel.wait(.15):
                raise InterruptedError()
            if self.lanes:
                before = counters(self.lanes, upload)
            try:
                rate = network_tasks.transfer(upload, PROBE_BYTES, self.proxy, self.cancel)
            except (OSError, RuntimeError, ValueError):
                if len(group) == 1:
                    rates.setdefault(group[0], 0)
                continue
            if rate is None or self.cancel.is_set():
                raise InterruptedError()
            if self.lanes and not used_group(before, counters(self.lanes, upload), group, PROBE_BYTES):
                continue
            if rate > 0:
                scores.setdefault(group, []).append(rate)
                if len(group) == 1:
                    rates[group[0]] = median(scores[group])
                    if upload and self.lanes:
                        self.lanes[group[0]-1].upload_hint = rates[group[0]]
        if not scores:
            raise RuntimeError(label+' probes failed')
        combined = next((median(values) for group, values in scores.items()
                         if len(group) == len(self.ids)), None)
        return winner(scores), rates, combined

    def apply(self, up, down, us, ds, combined, persist=True):
        self.download(down)
        if self.cancel.is_set():
            raise InterruptedError()
        self.up = up
        self.samples = us, ds
        self.combined = combined
        if persist and self.cache is not None:
            self.cache.save(us, ds)

    def run(self, wait_for_results=False):
        old = self.up, self.down, self.samples, self.combined
        self.error = ''
        success = False
        try:
            self.download(self.down)  # Check compatibility before spending data.
            up, us, combined_up = self.choose(True)
            self.up = up
            self.testing = None
            down, ds, combined_down = self.choose(False)
            self.apply(up, down, us, ds, (combined_down, combined_up), persist=False)
            self.testing = None
            self.report('calibrated',json.dumps(dict(up=self.up,down=self.down,combined=self.combined)))
            if wait_for_results:
                self.decision.wait()
            success = not self.cancel.is_set()
            if success and self.cache is not None:
                self.cache.save(us, ds)
        except InterruptedError:
            pass
        except (RuntimeError, OSError, ValueError) as exc:
            self.error = str(exc)
        finally:
            if not success:
                self.up, self.samples, self.combined = old[0], old[2], old[3]
                try:
                    self.download(old[1])
                except (RuntimeError, OSError):
                    self.error = 'Relay did not confirm reset'
            self.testing = None
            if self.error:
                self.report('error',self.error)

    def telemetry(self, live, uploads, protected=False):
        directions = []
        test = self.testing
        dl = set(self.down) & live or live
        for j in self.ids:
            row = ['Active' if protected or j in allowed else 'Paused' for allowed in (dl, uploads)]
            if test and not protected:
                upload, group = test
                row[int(upload)] = 'Testing' if j in group else 'Waiting'
            directions.append(row if j in live else ['Retrying']*2)
        us,ds = self.samples
        routes = None
        if len(self.ids)>1 and not protected and not (self.worker and self.worker.is_alive()):
            routes = dict(down=sorted(dl), up=sorted(uploads),
                          trial=any(p.trial for p in self.policies))
        return dict(directions=directions, routes=routes, samples=[us.get(i) for i in self.ids],
                    dsamples=[ds.get(i) for i in self.ids])
