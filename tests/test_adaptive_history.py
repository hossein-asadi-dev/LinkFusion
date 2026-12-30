import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
import adaptive_history as history


def lane(sent,retries,rate,count,delay):
    return dict(pushes=sent,retries=retries,mbps=rate,count=count,delay=delay,
                switches=0,switch_ms=0,wire=sent*1000)


class AdaptiveHistory(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ,LOCALAPPDATA=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.started = '2026-12-29 12:00:00+03:30'
        self.names = ['Ethernet 2','Wi-Fi']
        self.stats = dict(elapsed=19,seconds=240,limit=30_000_000,wire=29_990_000,
                          passed=2,failed=0,excluded=1,speeds=[10,10,10],
                          lanes=[lane(100,4,3,1,.08),lane(300,0,7,3,.12)])
        self.points = [dict(rate=10,size=1_000_000,time=1,weights=[85,100]),
                       dict(rate=1,size=66_000,time=2,weights=[85,100])]
        self.routes = [dict(time=.5,action='Weight 85%',group=[1],reason='KCP retries 4.00%')]

    def save(self,reason='Stopped at data limit'):
        return history.save(self.started,'Demo / UDP / Proxy / Relay test session',
                            self.names,reason,self.stats,self.points,self.routes)

    def test_round_trip_same_second_and_selected_deletion(self):
        self.assertEqual(history.runs(),{})
        first,second = self.save(),self.save('Duration reached')
        runs = history.runs()
        self.assertEqual(list(runs),[second,first])
        self.assertEqual(runs[first]['session'],'Demo / UDP / Proxy')
        self.assertEqual(runs[first]['weights'],1)
        self.assertNotIn('points',runs[first])
        self.assertEqual(history.timeline(second),[self.points,self.routes])
        history.remove([first])
        self.assertEqual(list(history.runs()),[second])
        with self.assertRaises(ValueError):history.timeline(first)

    def test_weighted_totals_and_link_name_matching(self):
        first = self.save()
        self.stats['speeds'] = [10,12,14]
        self.names.reverse()
        self.stats['lanes'] = [lane(300,0,8,1,.03),lane(100,2,2,1,.06)]
        second = self.save()
        runs = history.runs()
        base,rows = history.comparison([runs[first],runs[second]])
        self.assertEqual(base,0)
        values = dict(rows)
        self.assertEqual(values['Mean Mbps'],['10.00','12.00  (+20.0%)'])
        self.assertEqual(values['KCP retries'],['1.00%','0.50%  (-0.50 pp)'])
        self.assertEqual(values['Mean ACK'],['50.00 ms','45.00 ms'])
        self.assertEqual(values['Ethernet 2 · retries'],['4.00%','2.00%'])
        self.assertEqual(values['Wi-Fi · upload share'],['70.00%','80.00%'])

    def test_partial_runs_never_used_for_deltas(self):
        canceled = self.save('Canceled')
        first = self.save()
        self.stats['speeds'] = []
        self.stats['lanes'] = [lane(0,0,0,0,0),lane(0,0,0,0,0)]
        last = self.save()
        records = history.runs()
        base,rows = history.comparison([records[k] for k in (canceled,first,last)])
        self.assertEqual(base,1)
        self.assertIn('Partial',dict(rows)['Status'][0])
        self.assertEqual(dict(rows)['Mean Mbps'],['10.00','10.00','—'])
        self.assertEqual(dict(rows)['KCP retries'][-1],'—')
        self.assertEqual(dict(rows)['Wi-Fi · upload share'][-1],'—')

    def test_disconnect_before_next_summary_keeps_only_observed_results(self):
        self.stats.update(passed=1,excluded=0)
        key = self.save('Tunnel disconnected')
        record = history.runs()[key]
        self.assertFalse(record['complete'])
        m = history.metrics(record)
        self.assertEqual(m['Passed / failed'],'2 / 0')
        self.assertEqual(m['Mean Mbps'],'10.00')
        self.assertEqual(m['KCP retries'],'—')
        self.assertEqual(m['Tunnel MB'],'—')

    def test_empty_and_invalid_runs_do_not_overwrite_prior_results(self):
        existing = self.save()
        self.assertIsNone(history.save(self.started,'Demo',self.names,'Canceled',None,[],[]))
        self.points[0]['rate'] = float('nan')
        with self.assertRaises(ValueError):self.save()
        self.assertEqual(list(history.runs()),[existing])
