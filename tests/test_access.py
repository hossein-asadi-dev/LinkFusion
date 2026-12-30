import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

base = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(base/part) for part in ('client', 'tools', 'server')]
import config_keys
import dual
import issue_access
import relay_access
import relay_profiles as profiles
from test_profiles import identity, certificate


class AccessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, LOCALAPPDATA=tmp.name, LINKFUSION_RELAY='')
        env.start()
        self.addCleanup(env.stop)
        self.file = Path(tmp.name)/'out.json'
        self.source = profiles.validate(dict(name='relay', server='192.0.2.1', keys=identity() | certificate()))
        self.bundle, self.secret, self.grant = issue_access.issue(
            self.source, 'one', 'relay-one', separate_activation=True)

    def test_first_grant_from_template_and_public_pins(self):
        folder = self.file.parent
        for key in ('known_hosts', 'linkfusion-server.pem'):
            (folder/key).write_text(self.source['keys'][key])
        template = {k: v for k, v in self.source.items() if k != 'keys'}
        args = ['issue_access.py', str(self.file), 'first', 'home-first', str(folder),
                '--pins', str(folder)]
        with patch.object(sys, 'argv', args), patch('builtins.print'):
            for invalid in (self.source, dict(template, server='192.0.2.2')):
                self.file.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    issue_access.main()
            self.file.write_text(json.dumps(template))
            issue_access.main()
        path = folder/'home-first'/'home-first.linkfusion.json'
        profile = profiles.read(path)
        self.assertEqual(profiles.modes(profile), ['UDP', 'MPTCP'])
        grant = profiles.read_object(profiles.root()/'issued'/'home-first'/'grant.json')
        self.assertNotIn('PRIVATE KEY', json.dumps(grant))
        self.assertEqual(grant['certificate'], profile['keys']['linkfusion-client.pem'])
        self.assertIn('start-restricted', relay_access.modify('', '', 'first', grant)[0])

    def test_default_issuer_one_file_or_text_no_prompts(self):
        profiles.install(profiles.decode_config(self.bundle, activation=self.secret))
        args = ['issue_access.py', 'relay-one', 'other', 'relay-other', str(self.file.parent)]
        with patch.object(sys, 'argv', args), patch('builtins.print'):
            issue_access.main()
            with self.assertRaises(ValueError):
                issue_access.main()
        folder = self.file.parent/'relay-other'
        config = folder/'relay-other.linkfusion.json'
        self.assertEqual(list(folder.iterdir()), [config])
        admin = profiles.root()/'issued'/'relay-other'
        self.assertEqual(list(admin.iterdir()), [admin/'grant.json'])
        grant = profiles.read_object(admin/'grant.json')
        self.assertNotIn('PRIVATE KEY', json.dumps(grant))
        self.assertNotEqual(grant['ssh'], self.grant['ssh'])
        name = profiles.import_file(config, self.fail, self.fail)
        installed = profiles.load(name)
        self.assertNotIn('_envelope', installed)
        self.assertEqual(profiles.modes(installed), ['UDP', 'MPTCP'])
        self.assertEqual(installed['keys']['linkfusion-client.pem'], grant['certificate'])
        self.assertEqual(installed['launcher'], 'restricted')
        self.assertEqual(installed['user'], 'linkfusion')
        self.assertNotIn('PRIVATE KEY', profiles.saved_path(name).read_text())
        text = profiles.export_text(name)
        profiles.delete(name)
        self.assertEqual(profiles.import_text(text, self.fail, self.fail), name)
        self.assertEqual(profiles.load(name), installed)
        auth, bundle = relay_access.modify('', '', 'other', grant)
        self.assertEqual(relay_access.modify(auth, bundle, 'other'), ('', ''))

    def test_split_activation_required_and_export_stays_split(self):
        secret = self.secret
        profiles.write_json(self.file, self.bundle)
        for key in (None, '', 'not-a-key', config_keys.encode(os.urandom(32))):
            with self.assertRaises(ValueError):
                profiles.import_file(self.file, activation=key)
        self.assertEqual(profiles.names(), [])
        name = profiles.import_file(self.file, activation=lambda:secret)
        self.assertEqual(name, 'relay-one')
        for mode in ('UDP', 'MPTCP'):
            self.assertEqual(profiles.connection(name, mode)['server'], self.source['server'])
        installed = profiles.load(name)
        for key in ('udp_key', 'linkfusion-client.key', 'linkfusion-client.pem'):
            self.assertNotEqual(installed['keys'][key], self.source['keys'][key])
        self.assertNotIn('PRIVATE KEY', json.dumps(self.grant))
        self.assertNotIn(secret, self.file.read_text())
        self.assertNotIn('PRIVATE KEY', profiles.saved_path(name).read_text())
        with self.assertRaises(ValueError):
            profiles.save(self.source, original=name)
        with self.assertRaises(ValueError):
            profiles.export_file(name, self.file, 'no-downgrade-allowed')
        profiles.export_file(name, self.file, plain=True)
        self.assertEqual(profiles.read_object(self.file), self.bundle)
        text = profiles.export_text(name)
        profiles.delete(name)
        with self.assertRaises(ValueError):
            profiles.import_text(text)
        self.assertEqual(profiles.import_text(text, activation=secret), name)

    def test_revoke_only_named_pair(self):
        envelope, secret, grant = issue_access.issue(
            self.source, 'two', 'relay-two', separate_activation=True)
        with self.assertRaises(ValueError):
            config_keys.activate(envelope, self.secret)
        self.assertNotEqual(self.grant['ssh'], grant['ssh'])
        self.assertNotEqual(self.grant['certificate'], grant['certificate'])
        orig = '# existing key\n', self.source['keys']['linkfusion-client.pem']
        first = relay_access.modify(*orig, 'one', self.grant)
        both = relay_access.modify(*first, 'two', grant)
        self.assertEqual(relay_access.modify(*both, 'two'), first)
        other = relay_access.modify(*both, 'one')
        self.assertNotIn(self.grant['ssh'], other[0])
        self.assertNotIn(self.grant['certificate'], other[1])
        self.assertIn(grant['certificate'], other[1])
        self.assertEqual(relay_access.modify(*other, 'two'), orig)
        self.assertIn('restrict,command="/opt/linkfusion/start-restricted ', first[0])
        with self.assertRaises(ValueError):
            relay_access.modify(*first, 'one', self.grant)
        with self.assertRaises(ValueError):
            relay_access.modify(*first, 'two', dict(grant, ssh=self.grant['ssh']))
        with self.assertRaises(ValueError):
            relay_access.modify(*first, 'missing')
        with self.assertRaises(ValueError):
            relay_access.modify(first[0], orig[1], 'one')
        with self.assertRaises(ValueError):
            relay_access.modify(*orig, 'bad\nname', self.grant)

    def test_udp_checks_resolved_address_before_connect(self):
        async def run():
            with patch.dict(os.environ, LINKFUSION_SERVER='8.8.8.8',
                            SSH_CONNECTION='10.1.1.2 5555 1.1.1.1 22'):
                for ip in ('8.8.8.8', '1.1.1.1', '127.0.0.1', '10.0.0.1'):
                    self.assertFalse(dual.permitted_destination(ip))
                self.assertTrue(dual.permitted_destination('9.9.9.9'))
                with patch.object(asyncio.get_running_loop(), 'getaddrinfo', new=AsyncMock(
                        return_value=[(None,None,None,None,('8.8.8.8',443))])), \
                        patch.object(asyncio,'open_connection',new=AsyncMock()) as dial, \
                        patch.object(dual,'send',new=AsyncMock()) as reply:
                    await dual.connect(1,'example.invalid',443)
                    dial.assert_not_called()
                    reply.assert_awaited_once_with(1,b'')
        asyncio.run(run())
