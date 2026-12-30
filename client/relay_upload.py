"""Direct uploads through the existing authenticated Relay UDP session."""
import asyncio
import os
import time

from link_test import UPLOAD_MB, snapshot, diagnostics

MODES = ((1, 4), (1,), (4,))
COMMANDS = {bytes([ord('0') + i*3 + j]): (mode, mb)
            for i, mode in enumerate(MODES) for j, mb in enumerate(UPLOAD_MB)}
MATRIX = {mb: code for mb,code in zip(UPLOAD_MB, (b'p', b'q', b'r'))}
COMMANDS.update({code: ((1,4),mb,True) for mb,code in MATRIX.items()})
CONNECT = b'CONNECT 127.0.0.1:19841 HTTP/1.1\r\nHost: 127.0.0.1:19841\r\n\r\n'


async def upload(port, lanes, count, payload):
    writers = []

    async def open_stream():
        reader, writer = await asyncio.open_connection('127.0.0.1', port)
        writers.append(writer)
        writer.write(CONNECT)
        await writer.drain()
        response = await reader.readuntil(b'\r\n\r\n')
        if response.split()[:2] != [b'HTTP/1.1', b'200']:
            raise RuntimeError('Relay benchmark unavailable. Connect with Relay test session enabled.')
        return reader, writer

    async def send(stream, chunk):
        reader, writer = stream
        writer.write(b'U' + len(chunk).to_bytes(4, 'big') + b'LFv1')
        for offset in range(4, len(chunk), 65536):
            writer.write(chunk[offset:offset+65536])
            await writer.drain()
            await asyncio.sleep(0)
        if await reader.readexactly(2) != b'OK':
            raise RuntimeError('Relay did not acknowledge the upload.')
        return time.monotonic()

    async def reorder(reader):
        # Older receivers close immediately after OK. Timing is optional.
        try:
            data = await asyncio.wait_for(reader.readexactly(6), .5)
        except (asyncio.IncompleteReadError, OSError, asyncio.TimeoutError):
            return None
        return int.from_bytes(data[2:], 'big') / 1000 if data.startswith(b'LF') else None

    tasks = []
    try:
        tasks = [asyncio.create_task(open_stream()) for _ in range(count)]
        streams = await asyncio.wait_for(asyncio.gather(*tasks), 9)
        size = len(payload)
        pieces = [payload[i*size//count:(i+1)*size//count] for i in range(count)]
        before = snapshot(lanes)
        switches = [p.switch_stats(time.monotonic()) for p in lanes]
        started = time.monotonic()
        tasks = [asyncio.create_task(send(stream, part)) for stream, part in zip(streams,pieces)]
        finished = await asyncio.wait_for(asyncio.gather(*tasks), max(15, size/100000))
        elapsed = max(finished)-started
        rows = diagnostics(before, snapshot(lanes), elapsed)
        for lane, stats, previous in zip(lanes, rows, switches):
            events, seconds, reason = lane.switch_stats(time.monotonic())
            stats.update(switches=events-previous[0], switch_ms=round(1000*(seconds-previous[1])),
                         reason=reason)
        waits = await asyncio.gather(*(reorder(reader) for reader,_ in streams))
        return dict(streams=count, rate=size*8e-6/elapsed, lanes=rows,
                    reorder=max(waits) if None not in waits else None)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for writer in writers:
            writer.close()


async def run_round(port, lanes, count, payload, cancel):
    task = asyncio.create_task(upload(port, lanes, count, payload))
    try:
        while not task.done():
            if cancel.is_set():
                raise InterruptedError
            await asyncio.wait([task], timeout=.08)
        return task.result()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def invalid_reason(group, row):
    if any(s['recovered'] or s['switches'] or s['switch_ms'] for s in row['lanes']):
        return 'Failover'
    for j, stats in enumerate(row['lanes'], 1):
        if j in group and stats['mbps'] < row['rate']*.001:
            return 'Missing link ACKs'
        if j not in group and stats['mbps'] > row['rate']*.005:
            return 'Other link used'
    return ''


def compare(selector, lanes, emit, mode, mb, matrix=False):
    old, old_down = selector.up, selector.down
    changed_down = False
    result = 'Complete'
    try:
        if mode not in MODES or mb not in UPLOAD_MB or not 1 <= len(lanes) <= 2:
            raise ValueError('Invalid Relay upload settings.')
        if matrix and (len(lanes)!=2 or mode!=(1,4)):
            raise ValueError('Choose two different adapters for this comparison.')
        groups = ((1,), (2,), (1,2)) if matrix else (selector.ids,)
        payload = memoryview(os.urandom(mb*1_000_000))
        for index, group in enumerate(groups):
            if selector.cancel.is_set():raise InterruptedError
            selector.up = group
            if matrix:
                changed_down = True
                selector.download(group)
            # Reverse the order on the second link to reduce warm-up bias.
            for count in (mode[::-1] if index==1 else mode):
                if selector.cancel.wait(.2):
                    raise InterruptedError
                label = f'Uploading {mb} MB to relay  ·  {count} stream' + ('s' if count>1 else '')
                if matrix:
                    emit(phase=label, path=index)
                    if not all(lanes[j-1].live(time.monotonic()) for j in group):
                        emit(direct=dict(path=index, streams=count, issue='Offline'))
                        continue
                else:
                    emit(phase=label)
                try:
                    row = asyncio.run(run_round(selector.port, lanes, count, payload, selector.cancel))
                except TimeoutError:
                    if not matrix:raise
                    emit(direct=dict(path=index, streams=count, issue='Timeout'))
                    continue
                if selector.cancel.is_set():
                    raise InterruptedError
                if matrix:
                    row.update(path=index,issue=invalid_reason(group,row))
                emit(direct=row)
    except InterruptedError:
        result = 'Canceled'
    except TimeoutError:
        result = 'Timed out waiting for Relay. Partial uploads are not scored.'
    except (OSError, EOFError, asyncio.LimitOverrunError):
        result = 'Relay upload interrupted. Check the tunnel and benchmark availability.'
    except (ValueError, RuntimeError) as exc:
        result = str(exc)
    finally:
        selector.up = old
        if changed_down:
            try:selector.download(old_down)
            except (RuntimeError,OSError):
                result = 'Relay did not confirm the original download selection.'
        emit(done=result)
