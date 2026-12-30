"""Portable, offline export of selected Adaptive load measurements."""
from datetime import datetime, timezone
import json
from pathlib import Path

import adaptive_history as history
import relay_profiles
from stability import MIN_SPEED_SAMPLE


def counters(row):
    return dict(kcp_sends=row.get('pushes'), kcp_retries=row.get('retries'),
                retry_pct=history.retry(row), ack_count=row.get('count'),
                ack_delay_sum_s=row.get('delay'), mean_ack_ms=history.ack(row),
                local_failovers=row.get('switches'), failover_ms=row.get('switch_ms'))


def summary(stats, names):
    lanes = stats['lanes']
    if lanes and len(lanes)!=len(names):
        raise ValueError('Adapter counters do not match the saved adapter list.')
    low, mean, high = stats['speeds'] or (None,None,None)
    total_rate = sum(lane.get('mbps',0) for lane in lanes)
    links = []
    for name,lane in zip(names,lanes):
        rate = lane.get('mbps')
        links.append(dict(adapter=name, **counters(lane), tunnel_bytes=lane.get('wire'),
                          acked_mbps=rate, upload_share_pct=100*rate/total_rate if total_rate and rate is not None else None,
                          rerouted_bytes=lane.get('recovered'), last_switch_reason=lane.get('reason')))
    return dict(elapsed_s=stats['elapsed'], duration_limit_s=stats.get('seconds'),
                tunnel_bytes=stats.get('wire'), data_limit_bytes=stats.get('limit'),
                reserved_payload_bytes=stats.get('reserved'), passed=stats['passed'], failed=stats['failed'],
                excluded_small=stats.get('excluded'), min_mbps=low, mean_mbps=mean, max_mbps=high,
                **counters(history.total(lanes)), links=links)


def sample(index, point, names):
    links = []
    weights = point.get('weights')
    readings = point.get('links',[])
    if (readings and len(readings)!=len(names)) or (weights is not None and len(weights)!=len(names)):
        raise ValueError('Timeline does not match the saved adapter list.')
    for i,name in enumerate(names):
        data = readings[i] if readings else {}
        links.append(dict(adapter=name, acked_mbps=data.get('speed'), retry_pct=data.get('retry'),
                          mean_ack_ms=data.get('ack'), upload_share_pct=data.get('share'),
                          weight_pct=weights[i] if weights is not None else None))
    return dict(sample=index, start_s=point.get('start'), end_s=point['time'], payload_bytes=point['size'],
                upload_mbps=point['rate'], scored=point['rate'] is not None and point['size']>=MIN_SPEED_SAMPLE,
                rerouted=point.get('rerouted'), adaptive_note=point.get('note'), links=links)


def decision(event, names):
    group = event['group']
    if any(type(n) is not int or not 1<=n<=len(names) for n in group):
        raise ValueError('Unknown adapter in a saved decision.')
    return dict(time_s=event['time'], action=event['action'], reason=event.get('reason'),
                group=group, adapters=[names[n-1] for n in group])


def export_json(keys, path):
    keys = sorted(set(keys))
    if not keys:raise ValueError('Select at least one test.')
    target = Path(path)
    if target.suffix.lower()!='.json':
        raise ValueError('Choose a .json filename.')
    if target.resolve().is_relative_to((relay_profiles.root()/'profiles').resolve()):
        raise ValueError('Export outside the saved profiles folder.')

    runs = []
    baseline = None
    with history.database() as db:
        for key in keys:
            row = db.execute('SELECT summary,timeline FROM runs WHERE id=?',(key,)).fetchone()
            if not row:
                raise ValueError(f'Run #{key} is no longer available. Refresh the selection.')
            saved = json.loads(row[0])
            points,events = json.loads(row[1])
            names = saved['names']
            if baseline is None and saved['complete']:baseline = key
            runs.append(dict(id=key, started_at=saved['started'], session=saved['session'], adapters=names,
                             status=saved['status'], complete=saved['complete'],
                             summary=summary(saved['stats'],names), weight_changes=saved['weights'],
                             samples=[sample(i,p,names) for i,p in enumerate(points,1)],
                             decisions=[decision(e,names) for e in events]))
    data = dict(format='LinkFusion Adaptive load', schema_version=1,
                exported_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                min_scored_bytes=MIN_SPEED_SAMPLE, baseline_run_id=baseline, runs=runs)
    relay_profiles.write_json(target,data)
