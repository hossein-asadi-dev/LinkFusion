import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
import link_test
import network_tasks
from selection import Selector


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.selector = Selector(2,18765,lambda data:self.selector.confirm(data))
        self.selector.up,self.selector.down = (2,), (1,)
        self.lanes = [SimpleNamespace(payload=[0,0],drop_until=0,capable=True,recovered=0,
                                      retry=SimpleNamespace(retransmits=0,pushes=0),ack_count=0,ack_time=0.,
                                      ack_bytes=0,redirected=0)
                      for _ in range(2)]
        self.events = []

    def compare(self, seconds=0, expected=((1,2),(1,2))):
        link_test.compare(self.selector,self.lanes,1,seconds,
                          lambda **data:self.events.append(data),True)
        self.assertEqual((self.selector.up,self.selector.down),expected)
        self.assertEqual(self.lanes[1].drop_until,0)

    def transfer(self,up,size,proxy,cancel,timeout):
        self.assertIsNone(proxy)
        group=self.selector.up if up else self.selector.down
        for i in group:
            self.lanes[i-1].payload[up]+=size//len(group)
        return len(group)*2

    def test_speeds(self):
        with patch.object(self.selector.cancel,'wait',return_value=False), \
             patch.object(network_tasks,'transfer',self.transfer):
            self.compare()
        rates=[event for event in self.events if event.get('count')==2]
        self.assertEqual([d['rate'] for d in rates],[2,2,2,2,4,4])
        self.assertTrue(rates[-1]['both'])

    def test_outage_and_recovery(self):
        clock=[0.]
        resume=threading.Event()
        def fake_wait(delay):
            clock[0]+=delay
            if self.lanes[1].drop_until and clock[0]>self.lanes[1].drop_until:
                resume.set()
            return False
        def transfer(up,size,*args,**kwargs):
            if size==3000000:
                resumed=resume.wait(2)
                self.lanes[0].recovered += 4096
                return resumed
            if size==2048 and self.lanes[1].drop_until>clock[0]:
                raise TimeoutError
            return self.transfer(up,size,*args,**kwargs)
        with patch.object(self.selector.cancel,'wait',fake_wait), \
             patch.object(link_test.time,'monotonic',lambda:clock[0]), \
             patch.object(network_tasks,'transfer',transfer):
            self.compare(4)
        probes=[e for e in self.events if 'total' in e]
        self.assertEqual(probes[-1]['passed'],0)
        self.assertIsNotNone(probes[-1]['recovery'])
        self.assertIn({'bulk':True,'rerouted':4096},self.events)

    def test_cancel(self):
        self.selector.cancel.set()
        self.compare(expected=((2,),(1,)))
        self.assertEqual(self.events[-1],dict(done='Canceled'))

    def test_apply_independent_winners_and_larger_upload(self):
        def speed(up,size,*args,**kwargs):
            self.assertEqual(size,1_000_000)
            self.transfer(up,size,*args,**kwargs)
            group=self.selector.up if up else self.selector.down
            return {(1,):(5.51,3.02),(2,):(8.36,3.99),(1,2):(10.34,3.80)}[group][up]
        with patch.object(self.selector.cancel,'wait',return_value=False), \
             patch.object(network_tasks,'transfer',speed):
            self.compare(expected=((2,),(1,2)))
        self.assertEqual(self.events[-1],dict(done='Complete',up=(2,),down=(1,2),combined=(10.34,3.8)))
        self.assertEqual(self.selector.samples[0][2],3.99)

    def test_failed_comparison_preserves_previous_selection(self):
        with patch.object(self.selector.cancel,'wait',return_value=False), \
             patch.object(network_tasks,'transfer',side_effect=TimeoutError):
            self.compare(expected=((2,),(1,)))
        self.assertNotIn('down',self.events[-1])

    def test_long_uploads_and_command_mapping(self):
        self.assertEqual(len(link_test.TESTS), 18)
        self.assertEqual(len(set(link_test.TESTS.values())), 18)
        self.assertFalse(set(link_test.TESTS) & {b'X',b'T',b'Y',b'N'})
        for mb in (5,10):
            with self.subTest(mb=mb), patch.object(self.selector.cancel,'wait',return_value=False), \
                    patch.object(network_tasks,'transfer',side_effect=self.transfer) as transfer:
                link_test.compare(self.selector,self.lanes,0,0,
                                  lambda **d:self.events.append(d),True,mb)
                self.assertEqual([c.args[1] for c in transfer.call_args_list],
                                 [1_000_000,mb*1_000_000]*6)
                self.assertTrue(all(c.kwargs['timeout'] >= mb*10 for c in transfer.call_args_list if c.args[0]))
                self.assertEqual(self.lanes[0].upload_hint, 2)

    def test_one_combined_upload_restores_and_reports_payload_split(self):
        def speed(up, size, proxy, cancel, timeout):
            self.assertTrue(up)
            self.assertEqual(size, 10_000_000)
            self.assertEqual(self.selector.up, (1,2))
            self.lanes[0].payload[1] += 3_000_000
            self.lanes[1].payload[1] += 7_000_000
            self.lanes[1].ack_count += 2
            self.lanes[1].ack_time += .05
            self.lanes[1].retry.retransmits += 3
            return 12
        with patch.object(self.selector.cancel,'wait',return_value=False), \
                patch.object(network_tasks,'transfer',side_effect=speed) as transfer, \
                patch.object(self.selector,'download') as download:
            link_test.compare(self.selector,self.lanes,0,0,lambda **d:self.events.append(d),False,10,True)
            download.assert_not_called()
            transfer.assert_called_once()
        self.assertEqual((self.selector.up,self.selector.down),((2,),(1,)))
        self.assertIn(dict(share=[30,70],retries=3,ack_ms=25),self.events)
        self.assertEqual(self.events[-1],dict(done='Complete',upload_rate=12))

    def test_cancel_long_upload_restores(self):
        def cancel(*args, **kwargs):
            self.selector.cancel.set()
        with patch.object(network_tasks,'transfer',cancel):
            link_test.compare(self.selector,self.lanes,0,0,lambda **d:self.events.append(d),True,5,True)
        self.assertEqual((self.selector.up,self.selector.down),((2,),(1,)))
        self.assertEqual(self.events[-1],dict(done='Canceled'))

    def test_automatic_address_is_not_a_second_link(self):
        with patch.object(network_tasks,'interfaces',return_value={
                '169.254.1.1':(5,'USB'),'10.0.0.1':(5,'USB')}):
            self.assertEqual(network_tasks.adapters(),{'10.0.0.1':'USB'})
