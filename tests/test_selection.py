import sys, pathlib, unittest
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'client'))
from selection import Selector,groups,winner,probe_mb

class TestSelection(unittest.TestCase):
 def setUp(self):
  self.s=Selector(3,18765,lambda msg:self.s.confirm(msg))
 def test_independent(self):
  seen=set()
  def speed(up,*args):
   group=frozenset(self.s.up if up else self.s.down)
   seen.add((up,group))
   return 9 if group==({1,3} if up else {2,3}) else 1
  with patch('network_tasks.transfer',speed):self.s.run()
  self.assertEqual(len(seen),14)
  self.assertEqual(self.s.up,(1,3))
  self.assertEqual(self.s.down,(2,3))
  self.assertEqual(self.s.telemetry({1,2,3},{1,3})['directions'],[['Paused','Active'],['Active','Paused'],['Active','Active']])
 def test_restore(self):
  self.s.up,self.s.down=(1,),(2,)
  with patch('network_tasks.transfer',side_effect=[2]*7+[TimeoutError()]*7):self.s.run()
  self.assertEqual((self.s.up,self.s.down),((1,),(2,)))
  self.assertTrue(self.s.error)
 def test_cancel(self):
  self.s.download((3,))
  with patch('network_tasks.transfer',side_effect=lambda *a:self.s.cancel.set()):self.s.run()
  self.assertEqual(self.s.down,(3,))
  self.assertFalse(self.s.up)
 def test_final_measurement(self):
  import threading
  self.s.up,self.s.down=(3,),(1,)
  self.s.samples=({3:9},{1:4})
  for commit in (False,True):
   calibrated=threading.Event()
   with patch.object(self.s,'choose',side_effect=[((1,),{1:8},10),((2,),{2:6},12)]), \
        patch.object(self.s,'report',side_effect=lambda *args:calibrated.set()):
    self.s.start()
    self.assertTrue(calibrated.wait(2))
    self.s.finish(commit)
    self.s.worker.join(2)
   self.assertFalse(self.s.worker.is_alive())
   expected=((1,),(2,),({1:8},{2:6})) if commit else ((3,),(1,),({3:9},{1:4}))
   self.assertEqual((self.s.up,self.s.down,self.s.samples),expected)
 def test_telemetry(self):
  self.s.down=(2,)
  self.s.testing=(True,(1,2))
  self.assertEqual(self.s.telemetry({1,2},{1})['directions'],
   [['Paused','Testing'],['Active','Testing'],['Retrying','Retrying']])
  self.assertEqual(self.s.telemetry({1,2,3},set(),True)['directions'],[['Active','Active']]*3)
 def test_bound(self):
  self.assertEqual(len(list(groups(range(8),{}))),7)
 def test_two_links(self):
  selector=Selector(2,18765,lambda msg:selector.confirm(msg))
  def speed(up,size,*args):
   self.assertEqual(size,1_000_000)
   group=selector.up if up else selector.down
   return {(1,):(5.51,3.02),(2,):(8.36,3.99),(1,2):(10.34,3.8)}[group][up]
  with patch.object(selector.cancel,'wait',return_value=False),patch('network_tasks.transfer',side_effect=speed) as transfer:
   selector.run()
  self.assertEqual(transfer.call_count,probe_mb(2))
  self.assertEqual((selector.up,selector.down),((2,),(1,2)))
  self.assertEqual(selector.combined,(10.34,3.8))
  self.assertEqual(selector.telemetry({1},{1})['directions'][0],['Active','Active'])
 def test_consistent_samples_preferred(self):
  self.assertEqual(winner({(1,):[4,4],(1,2):[15]}),(1,))
  self.assertEqual(winner({(1,2):[5,3],(2,):[4,4]}),(2,))
 def test_fallback_does_not_win_for_failed_candidate(self):
  lanes=[SimpleNamespace(payload=[0,0]) for _ in range(2)]
  selector=Selector(2,18765,lambda msg:selector.confirm(msg),lanes=lanes)
  def speed(up,size,*args):
   lanes[1].payload[up]+=size
   return 1 if (selector.up if up else selector.down)==(2,) else 20
  with patch.object(selector.cancel,'wait',return_value=False),patch('network_tasks.transfer',speed):
   selector.run()
  self.assertEqual((selector.up,selector.down),((2,),(2,)))
if __name__=='__main__':unittest.main()
