import json
from pathlib import Path
import socket
import sys
import threading
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
import LinkFusionTun as helper
import windows_routing as routing


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.route = routing.Routing()
        self.addCleanup(self.route.close)

    def test_scoped_config(self):
        for mode in ('udp', 'mptcp'):
            config = json.loads(helper.config('192.0.2.3', mode))
            tun = config['inbounds'][0]
            self.assertIn('192.0.2.3/32', tun['route_exclude_address'])
            self.assertEqual(tun['dns_mode'], 'disabled')
            self.assertFalse(tun['strict_route'])
            self.assertEqual(config['route']['final'], 'direct')
            rule = config['route']['rules'][-1]
            self.assertEqual(rule['network'], 'tcp')
            self.assertEqual(rule.get('port'), [80,443] if mode == 'udp' else None)
            self.assertEqual(config['outbounds'][0]['type'], 'http')
        with self.assertRaises(ValueError):
            helper.config('not-an-ip','udp')

    @patch.object(helper,'binary')
    @patch.object(routing,'elevate')
    @patch.object(routing,'reachable', return_value=False)
    @patch.object(routing,'adapter_state',side_effect=[b'busy', b'absent'])
    def test_preflight_leaves_network_alone(self, state, probe, elevate, binary):
        for reason in ('Conflicting adapter', 'Internet check'):
            with self.assertRaisesRegex(RuntimeError,reason):
                self.route.start('192.0.2.3','udp')
        elevate.assert_not_called()

    def fake_helper(self, port, token, *_):
        self.done = threading.Event()
        def run():
            with socket.create_connection(('127.0.0.1',port),3) as conn:
                conn.sendall(token)
                while conn.recv(32):
                    pass
            self.done.set()
        threading.Thread(target=run, daemon=True).start()

    def connect(self, internet=True):
        with patch.object(helper,'binary'), patch.object(routing,'elevate',self.fake_helper), \
             patch.object(routing,'adapter_state',side_effect=[b'absent',b'up']), \
             patch.object(routing,'reachable',side_effect=[True,internet]):
            self.route.start('192.0.2.3','udp')

    def test_disconnect_is_idempotent(self):
        self.connect()
        self.route.close()
        self.route.close()
        self.assertTrue(self.done.wait(1))

    def test_failed_activation_stops_helper(self):
        with self.assertRaisesRegex(RuntimeError,'Tunnel failed'):
            self.connect(False)
        self.assertTrue(self.done.wait(1))

    def test_monitor_tolerates_one_failure_then_releases(self):
        self.connect()
        failed = Mock()
        with patch.object(self.route.stopped,'wait',return_value=False), \
             patch.object(routing,'reachable',side_effect=[False,True,False,False]) as probe:
            self.route.monitor(failed)
        self.assertEqual(probe.call_count,4)
        self.assertTrue(self.done.wait(1))
        failed.assert_called_once()

    @unittest.skipUnless(sys.platform == 'win32','Windows job objects')
    def test_owner_crash_stops_only_owned_process(self):
        import subprocess
        import ctypes
        # A harmless sleeping child stands in for sing-box. No TUN or UAC.
        code = """import sys,subprocess
sys.path.insert(0,sys.argv[1])
import LinkFusionTun
p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(10)'],
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
job=LinkFusionTun.own_proxy(p)
print(p.pid,flush=True)
sys.stdin.read()
"""
        kernel = ctypes.WinDLL('kernel32')
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p,ctypes.c_ulong]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        with subprocess.Popen([sys.executable,'-B','-c',code,str(Path(helper.__file__).parent)],
                              stdin=-1,stdout=-1) as owner:
            child = kernel.OpenProcess(0x100000,False,int(owner.stdout.readline()))
            self.assertTrue(child)
            try:
                self.assertEqual(kernel.WaitForSingleObject(child,0),258)
                owner.kill()
                self.assertEqual(kernel.WaitForSingleObject(child,3000),0)
            finally:
                kernel.CloseHandle(child)
