import asyncio
import datetime
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
import config_keys
import relay_profiles as profiles
from profile_editor import installed


def identity():
    key = ed25519.Ed25519PrivateKey.generate()
    private = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.OpenSSH, ser.NoEncryption())
    public = key.public_key().public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH)
    return dict(udp_key=private.decode(), known_hosts='192.0.2.1 ' + public.decode() + '\n')


def certificate(host='linkfusion-server'):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, host)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(1).not_valid_before(now)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
            .not_valid_after(now + datetime.timedelta(days=1)).sign(key, hashes.SHA256()))
    pem = cert.public_bytes(ser.Encoding.PEM).decode()
    private = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()).decode()
    return dict(zip(config_keys.TLS, [pem, private, pem]))


class ProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, LOCALAPPDATA=tmp.name, LINKFUSION_RELAY='')
        env.start()
        self.addCleanup(env.stop)
        self.source = Path(tmp.name) / 'new.json'
        self.data = dict(name='Lab', server='192.0.2.1')
        self.password = 'test unique passphrase'

    def test_gaming_activation(self):
        for enabled in (True, False):
            envelope, secret = config_keys.split_config(dict(self.data, keys=identity(), gaming=enabled))
            self.assertIs(profiles.decode_config(envelope, activation=secret)['gaming'], enabled)
        with self.assertRaises(ValueError):
            profiles.validate(dict(self.data, gaming='false'))

    def test_legacy_tls_profile_keeps_pinned_identity(self):
        files = certificate('legacy-server')
        old = {k.replace('linkfusion-', 'legacy-'): v for k, v in files.items()}
        def decode(fields):
            return profiles.decode_config(dict(format=profiles.PLAIN_FORMAT,
                                               profile=dict(self.data, keys=fields)))
        settings = decode(old)
        self.assertEqual(settings['keys'], files)
        self.assertEqual(config_keys.server_name(settings), 'legacy-server')
        self.assertTrue(config_keys.tls_context(settings).check_hostname)
        with self.assertRaises(ValueError):
            decode(dict(old, **files))
        with self.assertRaises(ValueError):
            decode({k.replace('legacy-client', 'other-client'): v for k, v in old.items()})

    def test_empty_and_stale_selection_never_falls_back(self):
        self.assertEqual(profiles.names(), [])
        self.assertEqual(profiles.selected([]), '')
        profiles.remember('west')
        profiles.saved_path('bad').parent.mkdir(parents=True, exist_ok=True)
        profiles.saved_path('bad').write_text('{"protected":123}')
        self.assertEqual(profiles.names(), [])
        profiles.save(self.data)
        self.assertEqual(profiles.selected([]), '')
        with self.assertRaises(FileNotFoundError):
            profiles.selected(['--profile', 'demo'])
        profiles.remember('Lab')
        self.assertEqual(profiles.selected([]), 'Lab')
        profiles.delete('Lab')
        self.assertEqual(profiles.selected([]), '')

    def test_template_and_name_independence(self):
        spec = dict(self.data, ssh_port=2222, udp_port=9500)
        self.source.write_text(json.dumps(spec))
        self.assertEqual(profiles.selected(['--profile', str(self.source)]), 'Lab')
        self.source.unlink()
        self.assertEqual(profiles.names(), ['Lab'])
        self.assertEqual(profiles.modes(profiles.load('Lab')), [])
        with self.assertRaises(ValueError):
            profiles.export_file('Lab', self.source, self.password)
        profiles.save(dict(spec, name='west'))
        profiles.save(dict(spec, name='demo'))
        os.environ['LINKFUSION_RELAY'] = 'demo'
        self.assertEqual(profiles.selected([]), 'Demo')
        self.assertEqual(profiles.selected(['--profile', 'lab']), 'Lab')
        profiles.delete('West')
        self.assertEqual(profiles.load('Demo'), dict(profiles.load('Lab'), name='demo'))

    def test_portable_config_and_local_protection(self):
        files = identity()
        data = dict(self.data, keys=files, user='tester', speed_test='MCI')
        profiles.save(data)
        profiles.export_file('Lab', self.source, self.password)
        content = self.source.read_text()
        for raw in (content, profiles.saved_path('Lab').read_text()):
            self.assertNotIn('PRIVATE KEY', raw)
            self.assertNotIn('192.0.2.1', raw)
            self.assertNotIn(self.password, raw)
        profiles.delete('Lab')
        with self.assertRaises(ValueError):
            profiles.import_file(self.source, 'wrong')
        self.assertFalse(profiles.names())
        self.assertEqual(profiles.import_file(self.source, self.password), 'lab')
        self.assertEqual(profiles.import_file(self.source, self.password), 'lab')
        self.source.unlink()
        saved = profiles.connection('Lab', 'UDP')
        self.assertEqual(saved, profiles.validate(data))
        with self.assertRaises(ValueError):
            profiles.connection('Lab', 'SSH')
        with config_keys.temporary_keys(saved, config_keys.SSH) as path:
            self.assertEqual((path/'udp_key').read_text(), files['udp_key'])
            args = profiles.ssh_args(saved, path)
            self.assertIn('-oStrictHostKeyChecking=yes', args)
            self.assertNotIn(files['udp_key'], ' '.join(args))
        self.assertFalse(path.exists())

    def test_imported_udp_launch_uses_only_config_and_removes_temporary_identity(self):
        import dual
        import network_tasks

        files = identity()
        data = dict(self.data, user='tester', udp_port=23456, keys=files)
        self.source.write_text(json.dumps(config_keys.pack(data, self.password)))
        name = profiles.import_file(self.source, self.password)
        self.source.unlink()
        spec = importlib.util.spec_from_file_location('client_peer', Path(dual.__file__).with_name('udp.py'))
        peer = importlib.util.module_from_spec(spec)
        ip = '192.0.2.2'
        proc = Mock(wait=AsyncMock())
        dirs = []

        async def launch(*args, **kwargs):
            key = Path(args[args.index('-i')+1])
            self.assertEqual(key.read_text(), files['udp_key'])
            dirs.append(key.parent)
            self.assertEqual(args[-2:], ('tester@192.0.2.1', '1 --relay-test'))
            self.assertIn('-oStrictHostKeyChecking=yes', args)
            return proc

        original_path = sys.path.copy()
        self.addCleanup(sys.path.__setitem__, slice(None), original_path)
        with patch.dict(os.environ, LINKFUSION_RELAY=name, LINKFUSION_SESSION_BENCH='1'), \
                patch.object(dual, 'server', False), patch.object(sys, 'argv', ['udp.py', ip]), \
                patch.object(network_tasks, 'interfaces', return_value={ip:(7, 'Test')}), \
                patch.object(asyncio, 'create_subprocess_exec', launch):
            spec.loader.exec_module(peer)
            peer.session = AsyncMock(side_effect=ConnectionError('failed handshake'))
            with self.assertRaises(ConnectionError):
                asyncio.run(peer.run())
        self.assertEqual(peer.udp_port, 23456)
        self.assertFalse(dirs[0].exists())
        proc.stdin.close.assert_called_once()

    def test_installed_folder_migration_and_rename(self):
        folder = Path(self.source.parent) / 'old'
        (folder/'auth').mkdir(parents=True)
        (folder/'server.txt').write_text('192.0.2.1')
        files = identity() | certificate()
        for key, value in files.items():
            dest = folder/'auth' if key in config_keys.TLS else folder
            (dest/key).write_text(value)
        profiles.save(installed(folder))
        profiles.save(dict(profiles.load('old'), name='next'), original='old')
        self.assertEqual(profiles.names(), ['Next'])
        profiles.export_file('next', self.source, self.password)
        profiles.delete('next')
        self.assertTrue((folder/'udp_key').is_file())
        os.environ['LOCALAPPDATA'] = str(self.source.parent/'new-user')
        profiles.import_file(self.source, lambda: self.password)
        new = profiles.connection('Next', 'MPTCP')
        self.assertEqual(profiles.modes(new), ['UDP', 'MPTCP'])
        self.assertEqual(new['keys'], files)
        self.assertFalse((profiles.root()/'next').exists())
        profiles.export_file('next', self.source)
        self.assertNotIn('keys', profiles.read(self.source))
        self.assertNotIn('PRIVATE KEY', self.source.read_text())

    def test_plain_file_and_pasted_text_are_self_contained(self):
        def no_password():
            self.fail('Password prompt for plain config')

        profiles.save(dict(self.data, keys=identity() | certificate()))
        original = profiles.load('Lab')
        profiles.export_file('Lab', self.source, plain=True)
        text = profiles.export_text('Lab')
        self.assertTrue(text.startswith('linkfusion://'))
        self.assertNotIn(chr(10), text)
        self.assertEqual(profiles.read(self.source, no_password), original)
        profiles.delete('Lab')
        self.assertEqual(profiles.import_text('  '+text[:80]+'\n'+text[80:]+' ', no_password), 'lab')
        self.assertEqual(profiles.load('Lab'), original)
        self.assertNotIn('PRIVATE KEY', profiles.saved_path('Lab').read_text())
        self.assertEqual(profiles.import_text(self.source.read_text(), no_password), 'lab')
        self.assertEqual(profiles.import_file(self.source, no_password), 'lab')
        self.assertEqual(profiles.names(), ['Lab'])

    def test_bad_text_and_conflicts_do_not_change_saved_credentials(self):
        profiles.save(dict(self.data, keys=identity()))
        old = profiles.load('Lab')
        with self.assertRaises(ValueError):
            profiles.export_file('Lab', self.source, self.password, plain=True)
        with self.assertRaises(ValueError):
            profiles.export_file('Lab', profiles.saved_path('Lab'), plain=True)
        for text in ('', 'linkfusion://?!', 'linkfusion://AA', 'linkfusion://Z',
                     'x'*(profiles.LIMIT+1), '[]',
                     json.dumps(dict(format=profiles.PLAIN_FORMAT,profile=self.data)),
                     json.dumps(dict(format=profiles.PLAIN_FORMAT,profile=dict(old,keys=identity()))),
                     json.dumps(dict(format=profiles.PLAIN_FORMAT,profile=dict(old,user='-oProxyCommand')))):
            with self.assertRaises(ValueError):
                profiles.import_text(text)
        self.assertEqual(profiles.load('Lab'), old)
        self.assertEqual(profiles.names(), ['Lab'])

    def test_corruption_and_unsafe_input(self):
        with self.assertRaises(ValueError):
            config_keys.pack({}, 'short')
        bundle = config_keys.pack(dict(self.data, keys=identity()), self.password)
        bundle['payload'] = 'XxXx' + bundle['payload'][4:]
        self.source.write_text(json.dumps(bundle))
        with self.assertRaises(ValueError):
            profiles.import_file(self.source, self.password)
        for data in [dict(self.data, keys=identity()), dict(name='home', relay='demo'),
                     dict(protected=123), dict(self.data, ssh_config='command')]:
            self.source.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                profiles.import_file(self.source)
        self.assertEqual(profiles.names(), [])

    def test_protect_existing_profiles(self):
        profiles.save(self.data)
        profiles.save(dict(self.data, name='two'))
        with self.assertRaises(ValueError):
            profiles.save(dict(self.data, name='two'), original='lab')
        with self.assertRaises(ValueError):
            profiles.save(dict(self.data, server='bad'), original='lab')
        with self.assertRaises(ValueError):
            profiles.export_file('lab', profiles.saved_path('two'))
        self.assertEqual(profiles.names(), ['Lab', 'Two'])

    def test_launchers_and_pinning(self):
        spec = dict(self.data, ssh_port=2201, keys=identity())
        with self.assertRaises(ValueError):
            profiles.save(spec)
        spec['keys']['known_hosts'] = spec['keys']['known_hosts'].replace('192.0.2.1', '[192.0.2.1]:2201')
        for launcher, expected in [('restricted', '2 --relay-test'), ('system', '/opt/linkfusion/start-udp 2 --relay-test')]:
            config = config_keys.validate(profiles.validate(dict(spec, launcher=launcher)))
            self.assertEqual(profiles.udp_command(config, 2, True), expected)
        self.assertIn('SSH', profiles.modes(dict(config, launcher='classic')))

    def test_reject_unsafe_and_invalid_fields(self):
        for change in (dict(name='../a'), dict(name='CON'), dict(user='-Ffile'),
                       dict(server='not-ip'), dict(udp_port=True), dict(ssh_port=0),
                       dict(mptcp_port=65536), dict(command='ignored'), dict(relay='foo'),
                       dict(launcher='shell'), dict(keys={'udp_key':'bad'}),
                       dict(keys=dict(identity(), udp_key='invalid')), dict(keys={'../key':'invalid'})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                profiles.save(dict(self.data, **change))
        self.assertEqual(profiles.names(), [])
