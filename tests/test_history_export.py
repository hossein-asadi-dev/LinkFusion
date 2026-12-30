import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
import adaptive_history as history
from history_export import export_json


class HistoryExport(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ,LOCALAPPDATA=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.target = Path(folder.name)/'گزارش.json'
        self.names = ['گوشی','Wi-Fi']
        self.lanes = [
            dict(mbps=3,pushes=100,retries=4,count=1,delay=.08,wire=300000,
                 recovered=500,switches=1,switch_ms=230,reason='silent'),
            dict(mbps=7,pushes=300,retries=0,count=3,delay=.12,wire=700000,
                 recovered=0,switches=0,switch_ms=0,reason='')]
        self.stats = dict(elapsed=19,seconds=240,limit=30000000,wire=1000000,reserved=266000,
                          passed=2,failed=1,excluded=1,speeds=[10,10,10],lanes=self.lanes)
        self.points = [
            dict(start=1,time=1.5,size=100000,rate=10,weights=[85,100],rerouted=True,
                 note='Persistent KCP retries',links=[
                     dict(speed=3,retry=4,ack=80,share=30),dict(speed=7,retry=0,ack=40,share=70)]),
            dict(start=2,time=2.5,size=100000,rate=None),
            dict(start=3,time=3.1,size=66000,rate=1)]
        self.decisions = [dict(time=1.2,action='Weight 85%',group=[1],reason='KCP retries 4.00%'),
                          dict(time=2.3,action='Reverted',group=[1,2],reason='Too few valid measurements')]

    def save(self,reason='Duration reached',session='Demo / UDP / Proxy'):
        return history.save('2026-12-29 12:00:00+03:30',session,self.names,reason,
                            self.stats,self.points,self.decisions)

    def test_selected_only_chronological_partial_and_complete(self):
        partial = self.save('Canceled')
        self.save(session='NOT SELECTED')
        complete = self.save()
        before = history.runs()
        export_json([complete,partial,complete],self.target)
        data = json.loads(self.target.read_text(encoding='utf8'))
        self.assertEqual(data['schema_version'],1)
        self.assertEqual(data['baseline_run_id'],complete)
        self.assertEqual([r['id'] for r in data['runs']],[partial,complete])
        self.assertNotIn('NOT SELECTED',self.target.read_text(encoding='utf8'))
        self.assertFalse(data['runs'][0]['complete'])
        summary = data['runs'][1]['summary']
        self.assertEqual(summary['retry_pct'],1)
        self.assertEqual(summary['mean_ack_ms'],50)
        self.assertEqual(summary['links'][0]['upload_share_pct'],30)
        self.assertEqual(summary['links'][0]['last_switch_reason'],'silent')
        self.assertEqual(summary['failover_ms'],230)
        self.assertEqual(history.runs(),before)

    def test_sample_order_units_failures_and_decision_reasons(self):
        self.stats['private'] = 'DO NOT EXPORT'
        self.points[0]['private'] = 'DO NOT EXPORT'
        export_json([self.save()],self.target)
        text = self.target.read_text(encoding='utf8')
        self.assertNotIn('DO NOT EXPORT',text)
        run = json.loads(text)['runs'][0]
        self.assertEqual([p['scored'] for p in run['samples']],[True,False,False])
        first,failed,tiny = run['samples']
        self.assertIsNone(failed['upload_mbps'])
        self.assertEqual(tiny['payload_bytes'],66000)
        self.assertEqual(first['adaptive_note'],'Persistent KCP retries')
        self.assertEqual(first['links'][0],dict(adapter='گوشی',acked_mbps=3,retry_pct=4,
                         mean_ack_ms=80,upload_share_pct=30,weight_pct=85))
        self.assertEqual(run['decisions'][0]['adapters'],['گوشی'])
        self.assertEqual(run['decisions'][1]['adapters'],self.names)
        self.assertEqual(run['decisions'][1]['reason'],self.decisions[1]['reason'])

    def test_interrupted_run_without_final_counters(self):
        self.stats = None
        export_json([self.save('Disconnected')],self.target)
        data = json.loads(self.target.read_text(encoding='utf8'))
        self.assertIsNone(data['baseline_run_id'])
        self.assertIsNone(data['runs'][0]['summary']['retry_pct'])
        self.assertEqual(len(data['runs'][0]['samples']),3)

    def test_invalid_selection_or_target_preserves_files(self):
        key = self.save()
        self.target.write_text('existing')
        for keys in ([],[key,key+1]):
            with self.assertRaises(ValueError):export_json(keys,self.target)
            self.assertEqual(self.target.read_text(),'existing')
        for path in (self.target.with_suffix('.sqlite3'),history.relay_profiles.root()/'profiles'/'home.json'):
            with self.assertRaises(ValueError):export_json([key],path)
        with patch.object(Path,'replace',side_effect=PermissionError):
            with self.assertRaises(PermissionError):export_json([key],self.target)
        self.assertEqual(self.target.read_text(),'existing')
        self.assertEqual(set(self.target.parent.iterdir()),{self.target,history.relay_profiles.root()})
