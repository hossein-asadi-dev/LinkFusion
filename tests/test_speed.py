import threading, sys, pathlib, unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'client'))
import network_tasks as net

class SpeedTest(unittest.TestCase):
    def simulate(self, answers):
        events=[]
        cancel=threading.Event()
        with patch.object(net,'transfer',side_effect=answers) as request:
            net.measure(cancel,lambda *e:events.append(e))
        return events, [call.args[1] for call in request.call_args_list]

    def test_timeout_keeps_completed_sample(self):
        events,sizes=self.simulate([12,1.5,TimeoutError()])
        self.assertIn(('result',(1,1.5)),events)
        self.assertIn('estimate',events[-1][1])

    def test_slow(self):
        events,sizes=self.simulate([10,.1])
        self.assertEqual(sizes,[8000000,64000])
        self.assertEqual(events[-1][0],'done')

    def test_fast(self):
        events,sizes=self.simulate([12,18,18,18,18,17])
        self.assertEqual(sum(sizes[1:]),4000000)
        self.assertIn(('result',(1,17)),events)

    def test_timeout_is_not_zero(self):
        events,_=self.simulate([10,TimeoutError()])
        self.assertEqual(events[-1],('error','Upload timed out'))
        self.assertEqual([x for x in events if x[0]=='result'],[('result',(0,10))])

    def test_download_failure_still_checks_upload(self):
        events,_=self.simulate([TimeoutError(),.1])
        self.assertIn(('result',(1,.1)),events)

if __name__=='__main__':unittest.main()
