"""Local Adaptive load runs. Listing and comparing runs never reads their charts."""
from contextlib import closing, contextmanager
import json
import sqlite3

import relay_profiles
from stability import MB, MIN_SPEED_SAMPLE


@contextmanager
def database():
    folder = relay_profiles.root()
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder/'adaptive-history.sqlite3', timeout=1)) as db, db:
        db.execute('''CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, summary TEXT NOT NULL, timeline TEXT NOT NULL
        )''')
        yield db


def save(started, session, names, outcome, stats, points, routes):
    if not points and not (stats and (stats['passed'] or stats['failed'])):
        return None
    status = {'Stopped at data limit':'Data limit', 'Duration reached':'Duration',
              'Canceled':'Canceled'}.get(outcome, 'Interrupted')
    # After an unexpected disconnect the most recent periodic report may
    # predate the final points. Do not mix those counters with newer samples.
    complete = status in ('Data limit','Duration')
    if not stats or stats['passed']+stats['failed'] < len(points):
        complete = False
        status = 'Interrupted'
        passed = [p for p in points if p['rate'] is not None]
        speeds = [p['rate'] for p in passed if p['size']>=MIN_SPEED_SAMPLE]
        stats = dict(elapsed=int(points[-1]['time']),passed=len(passed),failed=len(points)-len(passed),
                     speeds=[min(speeds),sum(speeds)/len(speeds),max(speeds)] if speeds else [],
                     excluded=len(passed)-len(speeds),lanes=[])
    summary = dict(started=started,session=session.removesuffix(' / Relay test session'),
                   names=list(names),status=status,complete=complete,stats=stats,
                   decisions=len(routes),weights=sum(e['action'].startswith('Weight ') for e in routes))
    with database() as db:
        return db.execute('INSERT INTO runs(summary,timeline) VALUES (?,?)', (
            json.dumps(summary,allow_nan=False),
            json.dumps([points,routes],separators=(',',':'),allow_nan=False))).lastrowid


def runs():
    with database() as db:
        return {key:json.loads(data) for key,data in db.execute('SELECT id,summary FROM runs ORDER BY id DESC')}


def timeline(key):
    with database() as db:
        row = db.execute('SELECT timeline FROM runs WHERE id=?',(key,)).fetchone()
        if not row:raise ValueError('Run no longer available')
        return json.loads(row[0])


def remove(keys):
    with database() as db:
        db.executemany('DELETE FROM runs WHERE id=?',[(key,) for key in keys])


def ratio(n,d):
    return n/d if d else None


def total(rows):
    if not rows:return {}
    return {k:sum(r[k] for r in rows) for k in ('count','delay','pushes','retries','switches','switch_ms')}


def retry(row):
    return ratio(100*row.get('retries',0),row.get('pushes'))


def ack(row):
    return ratio(1000*row.get('delay',0),row.get('count'))


def number(value, suffix=''):
    return '—' if value is None else f'{value:.2f}{suffix}'


def metrics(run):
    stats = run['stats']
    rows = stats['lanes']
    combined = total(rows)
    low, mean, high = stats['speeds'] or (None,None,None)
    seconds = stats['elapsed']
    return {
        'Status':run['status'] if run['complete'] else 'Partial · '+run['status'],
        'Elapsed':f'{seconds//60:02d}:{seconds%60:02d}',
        'Limits':f"{stats['seconds']//60} min / {stats['limit']/MB:g} MB" if 'limit' in stats else '—',
        'Tunnel MB':number(stats['wire']/MB) if 'wire' in stats else '—',
        'Passed / failed':f"{stats['passed']} / {stats['failed']}",
        'Small uploads excluded':str(stats.get('excluded',0)),
        'Mean Mbps':number(mean),
        'Min / max Mbps':number(low)+' / '+number(high),
        'KCP retries':number(retry(combined),'%'),
        'Mean ACK':number(ack(combined),' ms'),
        'Local failovers':str(combined.get('switches','—')),
        'Decisions / weight changes':f"{run['decisions']} / {run['weights']}",
        'Test payload MB':number(stats['reserved']/MB) if 'reserved' in stats else '—',
        'Retries / sends':f"{combined['retries']:,} / {combined['pushes']:,}" if combined else '—',
    }


def comparison(selected):
    """Run columns in save order, with changes relative to the oldest complete run."""
    if not selected:return None,[]
    columns = [metrics(r) for r in selected]
    baseline = next((i for i,r in enumerate(selected) if r['complete']),None)
    names = list(dict.fromkeys(name for r in selected for name in r['names']))
    for i,(run,col) in enumerate(zip(selected,columns)):
        rows = run['stats']['lanes']
        if run['complete'] and i!=baseline:
            ref = selected[baseline]['stats']
            speeds = run['stats']['speeds']
            if speeds and ref['speeds'] and ref['speeds'][1]:
                col['Mean Mbps'] += f"  ({100*(speeds[1]/ref['speeds'][1]-1):+.1f}%)"
            pct, prior = retry(total(rows)),retry(total(ref['lanes']))
            if pct is not None and prior is not None:
                col['KCP retries'] += f'  ({pct-prior:+.2f} pp)'
        by_name = dict(zip(run['names'],rows))
        for name in names:
            row = by_name.get(name,{})
            col[name+' · retries'] = number(retry(row),'%')
            col[name+' · retries / sends'] = f"{row['retries']:,} / {row['pushes']:,}" if row else '—'
            col[name+' · ACK'] = number(ack(row),' ms')
            col[name+' · tunnel MB'] = number(row['wire']/MB) if row else '—'
            share = ratio(100*row.get('mbps',0),sum(r.get('mbps',0) for r in rows)) if row else None
            col[name+' · upload share'] = number(share,'%')
            col[name+' · failovers'] = f"{row['switches']} / {row['switch_ms']/1000:.2f} s" if row else '—'
    return baseline, [(label,[c[label] for c in columns]) for label in columns[0]]
