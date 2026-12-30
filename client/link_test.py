"""Two-link UDP measurements. All operations run off the Tk and asyncio threads."""
from concurrent.futures import ThreadPoolExecutor
from statistics import median
import time

import network_tasks
from selection import PROBE_BYTES, TWO_LINK_ORDER, counters, used_group, winner

UPLOAD_MB = (1, 5, 10)
# Single-byte local control protocol. Keep A-E compatible with the 1 MB test.
TESTS = {}
for mb, codes in zip(UPLOAD_MB, (b'ABCDEk', b'abcdel', b'fghijm')):
    for code, (index, seconds, only) in zip(codes, (
            (0,0,False), (0,4,False), (1,4,False), (0,14,False), (1,14,False), (0,0,True))):
        TESTS[bytes([code])] = index, seconds, mb, only


def snapshot(lanes):
    return [(p.ack_bytes, p.ack_count, p.ack_time, p.retry.retransmits, p.retry.pushes,
             p.recovered+p.redirected)
            for p in lanes]


def diagnostics(before, after, elapsed):
    rows = []
    for start, end in zip(before, after):
        size, count, delay, retries, pushes, repaired = (b-a for a,b in zip(start,end))
        rows.append(dict(mbps=size*8e-6/elapsed, retries=retries, count=count, delay=delay,
                         pushes=pushes, retry_pct=100*retries/pushes if pushes else None,
                         ack_ms=delay*1000/count if count else None, recovered=repaired))
    return rows


def compare(selector, lanes, index, seconds, emit, routed, upload_mb=1, upload_only=False):
    old_up, old_down = selector.up, selector.down
    cancel = selector.cancel
    proxy = None if routed else selector.proxy
    samples = {}
    outcome = 'Complete'
    applied = {}
    candidates = ((1,), (2,), (1, 2))
    shares = [0, 0]
    retries = acks = ack_time = 0

    def wait(delay=0):
        if cancel.wait(max(0, delay)):
            raise InterruptedError

    def request(up, size, timeout):
        try:
            return network_tasks.transfer(up, size, proxy, cancel, timeout=timeout)
        except (OSError, ValueError, RuntimeError):
            return None

    try:
        if len(lanes) != 2 or index not in (0, 1) or seconds not in (0, 4, 14):
            raise ValueError('Two active links required.')
        if upload_mb not in UPLOAD_MB or (upload_only and seconds):
            raise ValueError('Invalid upload test settings.')
        order = ((1, 2),) if upload_only else TWO_LINK_ORDER
        for step, group in enumerate(order, 1):
            wait()
            row = group[0]-1 if len(group) == 1 else 2
            selector.up = group
            if not upload_only:
                selector.download(group)
            wait(.2)
            for up in ((True,) if upload_only else (False, True)):
                wait()
                size = upload_mb * 1_000_000 if up else PROBE_BYTES
                label = 'Upload' if up else 'Download'
                emit(phase=f'{label} {size//1_000_000} MB  ·  Sample {step} of {len(order)}', row=row)
                before = counters(lanes, up)
                if up and row == 2:
                    prior = snapshot(lanes)
                rate = request(up, size, max(15, 10*upload_mb) if up else 15)
                wait()
                after = counters(lanes, up)
                measured = used_group(before, after, group, size)
                values = samples.setdefault((row, up), [])
                # A fallback to the other link must not win a single-link test.
                if rate and measured:
                    values.append(rate)
                    if up and row != 2:
                        lanes[row].upload_hint = median(values)
                    elif up:
                        for j in range(2):
                            shares[j] += after[j] - before[j]
                        rows = diagnostics(prior, snapshot(lanes), size*8e-6/rate)
                        emit(last_upload=rows)
                        retries += sum(r['retries'] or 0 for r in rows)
                        acks += sum(r['count'] for r in rows)
                        ack_time += sum(r['delay'] for r in rows)
                        emit(share=[100*n/sum(shares) for n in shares], retries=retries,
                             ack_ms=1000*ack_time/acks if acks else None)
                emit(row=row, up=up, rate=median(values) if values else None,
                     count=len(values), attempts=1 if upload_only else 2, both=row==2 and measured)
        if upload_only:
            if not samples[2, True]:
                raise RuntimeError('No valid combined upload. Check both links and retry.')
            applied = dict(upload_rate=samples[2, True][0])
            return
        def best(upload):
            scores = {group:samples[row,upload] for row,group in enumerate(candidates)}
            singles = {j:median(scores[(j,)]) if scores[(j,)] else 0 for j in (1,2)}
            return winner(scores), singles

        up, us = best(True)
        down, ds = best(False)
        if seconds:
            emit(phase='Starting a 3 MB download')
            with ThreadPoolExecutor(max_workers=1) as pool:
                bulk = pool.submit(request, False, 3000000, 27)
                wait(.65)
                if bulk.done():
                    raise RuntimeError('Download ended before the interruption. Retry the test.')
                lane = lanes[index]
                survivor = lanes[1-index]
                baseline = survivor.recovered
                negotiated = lane.capable and survivor.capable
                start = time.monotonic()
                lane.drop_until = start + seconds
                emit(phase='Testing interruption', interrupted=True)
                passed = total = 0
                recovered = None
                while time.monotonic() < start + seconds + 10:
                    wait()
                    stamp = time.monotonic()
                    before = sum(p.payload[0] for p in lanes)
                    ok = request(False, 2048, 1)
                    wait()
                    end = time.monotonic()
                    ok = bool(ok and sum(p.payload[0] for p in lanes)-before >= 2048)
                    if end <= start + seconds:
                        total += 1
                        passed += int(ok)
                    elif stamp >= start + seconds and ok:
                        recovered = round(end-start-seconds, 2)
                    emit(phase='Testing interruption' if end < start+seconds else 'Checking recovery',
                         passed=passed, total=total, recovery=recovered)
                    if recovered is not None:
                        break
                    wait(stamp+1.15-end)
                completed = bool(bulk.result())
                emit(bulk=completed, rerouted=survivor.recovered-baseline if negotiated else None)
                wait()
                if recovered is None:
                    outcome = 'No successful probe within 10 s of link restoration'
        wait()
        combined = tuple(median(samples[2,i]) if samples[2,i] else None for i in (False, True))
        selector.apply(up, down, us, ds, combined)
        applied = dict(up=up, down=down, combined=combined)
    except InterruptedError:
        outcome = 'Canceled'
    except Exception as exc:
        outcome = str(exc)
    finally:
        for lane in lanes:
            lane.drop_until = 0
        if upload_only:
            selector.up = old_up
        elif not applied:
            selector.up = old_up
            try:
                selector.download(old_down)
            except Exception:
                outcome += ' · Relay did not confirm the original link selection'
        emit(done=outcome, **applied)
