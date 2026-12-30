from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

base = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(base/part) for part in ('admin', 'server', 'client')]
import manager
import relay_admin as admin
import relay_policy as policy
import relay_profiles as profiles
import relay_access as access
from test_profiles import identity, certificate


class AdminTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root/'relay'
        (self.home/'.ssh').mkdir(parents=True)
        for obj in [patch.dict(os.environ, LOCALAPPDATA=temp.name),
                    patch.object(admin, 'HOME', self.home)]:
            obj.start()
            self.addCleanup(obj.stop)
        self.auth = self.home/'.ssh/authorized_keys'
        self.pem = self.home/'clients.pem'
        self.auth.write_text('# untagged\n')
        self.pem.write_text('')
        admin.handle({}, bootstrap=True)
        self.source = profiles.validate(dict(name='source', server='192.0.2.1', keys=identity() | certificate()))
        manager.setup(self.source, self.auth, 'relay')
        self.app = manager.Manager()
        self.app.request = lambda args: admin.handle(args)['users']

    def add(self, user='alpha', **kwargs):
        return next(r for r in self.app.change('add', user=user, **kwargs) if r['user'] == user)

    def test_issue_copy_export_rotate_revoke(self):
        row = self.add()
        self.assertEqual(row['status'], 'Offline')
        self.assertNotIn('PRIVATE KEY', str(self.app.source))
        self.assertNotIn('PRIVATE KEY', self.pem.read_text()+self.auth.read_text())
        self.assertTrue(all('PRIVATE KEY' not in p.read_text() for p in manager.vault().glob('*.json')))
        exported = self.app.export(row, self.root)
        name = profiles.import_file(exported)
        self.assertEqual(profiles.modes(profiles.load(name)), ['UDP', 'MPTCP'])
        self.assertEqual(profiles.import_text(self.app.text(row)), name)
        self.assertNotEqual(profiles.load(name)['keys']['udp_key'], self.source['keys']['udp_key'])
        self.assertNotIn('identity', exported.read_text())
        other = self.add('bravo')
        with self.assertRaises(ValueError):
            self.add()
        meter = policy.Meter(row['id'], 'UDP', self.home)
        self.addCleanup(meter.close)
        self.assertTrue(meter.charge(701, upload=True))
        rotated, unchanged = self.app.change('rotate', row)
        self.assertEqual(other, unchanged)
        self.assertFalse(meter.refresh())
        self.assertNotEqual(row['id'], rotated['id'])
        self.assertNotIn(row['id'], self.auth.read_text())
        self.assertEqual(rotated['upload'], 701)
        with self.assertRaises(ValueError):
            self.app.change('revoke', row)
        revoked, unchanged = self.app.change('revoke', rotated)
        self.assertFalse(self.app.available(revoked))
        self.assertEqual(revoked['status'], 'Revoked')
        self.assertEqual(other, unchanged)
        self.assertTrue(self.auth.read_text().startswith('# untagged\n'))
        with self.assertRaises(PermissionError):
            policy.Meter(rotated['id'], 'MPTCP', self.home)
        enabled = self.app.change('rotate', revoked)[0]
        self.assertNotEqual(enabled['id'], rotated['id'])
        self.assertEqual(enabled['upload'], 701)

    def test_shared_budget_expiry_and_heartbeat(self):
        row = self.add(limit=1500)
        up = policy.Meter(row['id'], 'UDP', self.home)
        down = policy.Meter(row['id'], 'MPTCP', self.home)
        self.addCleanup(up.close)
        self.addCleanup(down.close)
        self.assertTrue(up.charge(500, upload=True))
        self.assertTrue(down.charge(999, upload=False))
        info = self.app.change('list')[0]
        self.assertEqual((info['online'], info['upload'], info['download']), (['UDP'], 500, 999))
        self.assertFalse(down.charge(80, upload=True))
        self.assertFalse(up.refresh())
        self.assertEqual(self.app.change('list')[0]['status'], 'Limit reached')
        with self.assertRaises(PermissionError):
            policy.Meter(row['id'], 'MPTCP', self.home)
        up.close()
        updated = self.app.change('edit', row, limit=2000)[0]
        self.assertEqual(updated['status'], 'Offline')
        with patch.object(policy.time, 'time', return_value=policy.deadline('2030-01-01')-1):
            edited = self.app.change('edit', updated, expires='2030-01-01')[0]
            m = policy.Meter(edited['id'], 'UDP', self.home)
            self.addCleanup(m.close)
            self.assertTrue(m.charge(123, upload=True))
        with patch.object(policy.time, 'time', return_value=policy.deadline('2030-01-01')):
            self.assertFalse(m.charge(200, upload=True))
            self.assertEqual(self.app.change('list')[0]['status'], 'Expired')
            with self.assertRaises(PermissionError):
                policy.Meter(edited['id'], 'MPTCP', self.home)

    def test_existing_users_default_to_eight_and_limits_follow_rotation(self):
        row = self.add()
        self.assertEqual(row['max_links'], 8)
        path = self.home/'users.json'
        old = json.loads(path.read_text())
        del old['alpha']['max_links']
        path.write_text(json.dumps(old))
        self.assertEqual(self.app.change('list')[0]['max_links'], 8)
        for invalid in (0, 9, True, 1.5, '2'):
            with self.assertRaises(ValueError):
                self.app.change('edit', row, max_links=invalid)
        self.assertEqual(self.app.change('list')[0], row)
        edited = self.app.change('edit', row, max_links=2)[0]
        self.assertEqual(edited['id'], row['id'])
        edited = self.app.change('edit', edited, limit=5000)[0]
        revoked = self.app.change('revoke', edited)[0]
        rotated = self.app.change('rotate', revoked)[0]
        self.assertEqual(rotated['max_links'], 2)
        self.assertEqual(rotated['limit'], 5000)

    def test_link_reservations_release_and_reduction(self):
        row = self.add(max_links=3)
        udp = policy.Meter(row['id'], 'UDP', self.home)
        self.addCleanup(udp.close)
        self.assertFalse(udp.claim(0))
        self.assertFalse(udp.claim(4))
        self.assertTrue(udp.claim(2))
        self.assertTrue(udp.claim(1))
        self.assertEqual(len(udp.slots), 2)
        if os.name == 'nt':
            # Windows locks are per handle. On Linux the relays run as separate processes.
            mp = policy.Meter(row['id'], 'MPTCP', self.home)
            self.addCleanup(mp.close)
            self.assertFalse(mp.claim(2))
            self.assertTrue(mp.claim(1))
            self.assertFalse(udp.claim(3))
            mp.close()
        self.assertTrue(udp.claim(3))
        edited = self.app.change('edit', row, max_links=2)[0]
        self.assertFalse(udp.refresh())
        udp.close()
        mp = policy.Meter(row['id'], 'MPTCP', self.home)
        self.addCleanup(mp.close)
        self.assertTrue(mp.claim(2))
        self.assertFalse(mp.claim(3))
        self.app.change('edit', edited, max_links=8)
        self.assertTrue(mp.refresh())
        self.assertTrue(mp.claim(8))
        self.assertFalse(mp.claim(9))
        self.assertEqual((self.home/'usage'/'alpha').stat().st_size, policy.RECORD.size)

    def test_limit_reply_requires_exact_control_message(self):
        with self.assertRaisesRegex(ValueError, 'Config limit: 3'):
            profiles.check_link_reply(b'LIMIT 3\n')
        for reply in (b'OK\n', b'', b'LIMIT 4\n' + bytes(100)):
            profiles.check_link_reply(reply)

    def test_bootstrap_existing_and_fail_closed(self):
        row = self.add()
        (self.home/'users.json').unlink()
        (self.home/'usage'/'alpha').unlink()
        current = admin.handle({}, bootstrap=True)['users'][0]
        self.assertEqual(row['id'], current['id'])
        with self.assertRaises(ValueError):
            admin.handle({}, bootstrap=True)
        for invalid in [dict(limit=-1), dict(expires='2030-02-31')]:
            with self.assertRaises(ValueError):
                self.app.change('edit', current, **invalid)
        with self.assertRaises(ValueError):
            self.app.change('add', user='../admin')
        meter = policy.Meter(row['id'], 'UDP', self.home)
        self.addCleanup(meter.close)
        (self.home/'users.json').write_text('{}')
        self.assertFalse(meter.refresh())
        with self.assertRaises(ValueError):
            self.app.change('list')

    def test_rollback_failed_rotation_and_lost_reply(self):
        row = self.add()
        original = access.replace
        def fail(path, data):
            if path.name == 'users.json':
                raise OSError('simulated error')
            original(path, data)
        with patch.object(access, 'replace', fail):
            with self.assertRaises(OSError):
                self.app.change('rotate', row)
        self.assertEqual(self.app.change('list'), [row])
        def lose_reply(args):
            self.assertNotIn('PRIVATE KEY', json.dumps(args))
            admin.handle(args)
            raise TimeoutError()
        with patch.object(self.app, 'request', lose_reply), self.assertRaises(TimeoutError):
            self.app.change('rotate', row)
        new = self.app.change('list')[0]
        self.assertNotEqual(new['id'], row['id'])
        self.assertTrue(self.app.available(new))
