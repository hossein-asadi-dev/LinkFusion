"""Periodic single-stream uploads over an existing Relay test session."""
import asyncio
import os
from time import monotonic

import relay_upload
from link_test import diagnostics, snapshot

MB = 1_000_000
MAX_MINUTES = 1440
MAX_MB = 10000
MIN_SAMPLE = 8192
MIN_SPEED_SAMPLE = 100_000


def command(minutes, mb, adaptive=False):
    if not (1 <= minutes <= MAX_MINUTES and 1 <= mb <= MAX_MB):
        raise ValueError(f'Use 1–{MAX_MINUTES} minutes and 1–{MAX_MB} MB.')
    return (b'V' if adaptive else b'S') + f'{minutes:04d}{mb:05d}'.encode('ascii')


def read_settings(read):
    # Fixed length so cancellation or another command can follow immediately.
    raw = b''
    while len(raw) < 9:
        part = read(9 - len(raw))
        if not part:
            break
        raw += part
    if len(raw) != 9 or not raw.isdigit():
        raise ValueError('Invalid stability test settings.')
    settings = int(raw[:4]), int(raw[4:])
    command(*settings)
    return settings


def sample_point(start, end, size, rate, rows):
    # All per-link rates use the same interval, so their ratio is the
    # acknowledged upload byte split, independent of tunnel keepalives.
    total = sum(row['mbps'] for row in rows)
    links = [dict(speed=r['mbps'], retry=r['retry_pct'], ack=r['ack_ms'],
                  share=100*r['mbps']/total if total else None) for r in rows]
    return dict(start=start, time=end, size=size, rate=rate, links=links,
                rerouted=any(r['recovered'] or r.get('switches') or r.get('switch_ms') for r in rows))


async def monitor(selector, lanes, emit, minutes, mb, events):
    duration, limit = minutes * 60, mb * MB
    started = next_sample = next_report = monotonic()
    before = snapshot(lanes)
    switches = [p.switch_stats(started) for p in lanes]
    initial_bytes = [p.wire_bytes for p in lanes]
    reserved = failed = passed = 0
    rates = []
    task = None
    adaptive = events is not None
    # Spread the budget over the requested time. Leave headroom for KCP,
    # encryption and replies. Low budgets get less frequent samples.
    rounds = min(duration // 10, limit // (2 * MIN_SAMPLE))
    interval = duration / rounds
    payload = memoryview(os.urandom(MB if adaptive else min(MB, limit * 4 // (5 * rounds))))

    def changes():
        while events:
            stamp, action, group, reason = events.popleft()
            emit(route=dict(time=max(0,stamp-started), action=action, group=group, reason=reason))

    def usage():
        return [p.wire_bytes - start for p, start in zip(lanes, initial_bytes)]

    def report(now):
        elapsed = now - started
        rows = diagnostics(before, snapshot(lanes), max(.001, elapsed))
        traffic = usage()
        for lane, row, prior, amount in zip(lanes, rows, switches, traffic):
            events, seconds, reason = lane.switch_stats(now)
            row.update(wire=amount, switches=events-prior[0], switch_ms=round(1000*(seconds-prior[1])),
                       reason=reason)
        emit(stability=dict(elapsed=int(elapsed), seconds=duration, wire=sum(traffic), limit=limit,
                            reserved=reserved, passed=passed, excluded=passed-len(rates), failed=failed, lanes=rows,
                            speeds=[min(rates), sum(rates)/len(rates), max(rates)] if rates else []))

    try:
        while True:
            now = monotonic()
            changes()
            if task and task.done():
                rate = rows = None
                try:
                    result = task.result()
                    rate, rows = result['rate'], result.get('lanes')
                    passed += 1
                    if len(sample)>=MIN_SPEED_SAMPLE:rates.append(rate)
                except (OSError, EOFError, asyncio.LimitOverrunError):
                    failed += 1
                except RuntimeError:
                    failed += 1
                    raise
                finally:
                    if rows is None:
                        rows = diagnostics(prior, snapshot(lanes), max(.001,now-sent))
                    point = sample_point(sent-started, now-started, len(sample), rate, rows)
                    if adaptive:
                        point['note'] = selector.upload_note()
                        point['weights'] = [selector.retry_policy.weights.get(j,100) for j in selector.ids]
                    emit(point=point)
                task = None
            if selector.cancel.is_set():
                return 'Canceled'
            if now - started >= duration:
                return 'Duration reached'
            # Charge unsuccessful attempts in full even if no ACK arrives.
            # Never suppress normal tunnel traffic to enforce a test budget.
            wire = sum(usage())
            charged = max(reserved, wire)
            if wire >= limit or (task is None and (limit - charged) * 4 // 5 < MIN_SAMPLE):
                return 'Stopped at data limit'
            if now >= next_report:
                report(now)
                next_report = now + 1
            if task is None and now >= next_sample:
                next_sample = now if adaptive else now + interval
                # Count idle probes, repairs and unrelated traffic against this
                # interval too. Skip a busy interval instead of catching up.
                target = limit if adaptive else min(limit, int(limit * (next_sample - started) / duration))
                allowance = (target - charged) * 4 // 5
                if allowance >= MIN_SAMPLE:
                    sample = payload[:allowance]
                    if adaptive:
                        # The remaining allowance only decreases in continuous mode.
                        # Don't train either upload policy on a tiny final request.
                        selector.ignore_upload = len(sample)<MIN_SPEED_SAMPLE
                    reserved += len(sample)
                    sent, prior = now, snapshot(lanes)
                    task = asyncio.create_task(relay_upload.upload(selector.port, lanes, 1, sample))
            await asyncio.sleep(min(.2, started + duration - now))
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        changes()
        report(monotonic())


def run(selector, lanes, emit, minutes, mb, adaptive=False):
    result = 'Stability test interrupted'
    try:
        command(minutes, mb)
        if not 1 <= len(lanes) <= 2:
            raise ValueError('Select one or two links.')
        with selector.stability_uploads(adaptive) as events:
            result = asyncio.run(monitor(selector, lanes, emit, minutes, mb, events))
    except (ValueError, RuntimeError, OSError) as exc:
        result = str(exc)
    finally:
        emit(done=result)
