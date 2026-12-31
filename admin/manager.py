"""Local management vault and pinned, noninteractive SSH transport."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess as sp
import sys

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE/'client'), str(BASE/'tools')]
import config_keys as keys
import issue_access
import network_tasks
import relay_profiles as profiles

ROUTES = '/opt/linkfusion/venv/bin/python -IB /opt/linkfusion-chain/route_admin.py'
COMMAND = 'python3 -IB /opt/linkfusion/relay_admin.py'


def vault():
    return Path(os.environ['LOCALAPPDATA'])/'LinkFusionAdmin'


def seal(path, obj):
    raw = json.dumps(obj).encode()
    profiles.write_json(path, dict(protected=keys.encode(keys.dpapi(raw))), replace=False)


def unseal(path):
    raw = profiles.read_object(path)['protected']
    return json.loads(keys.dpapi(base64.b64decode(raw, validate=True), decrypt=True))


def fingerprint(config):
    cert = config['profile']['keys']['linkfusion-client.pem']
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert)).hexdigest()


def key_path(digest):
    if not re.fullmatch('[a-f0-9]{64}', digest):
        raise ValueError('Invalid relay identity')
    return vault()/(digest+'.json')


def setup(source, identity, label, adapter=''):
    """One trusted setup, independent of subsequent consumer edits or deletions."""
    if source['launcher'] != 'restricted' or source['user'] != 'linkfusion':
        raise ValueError('Select a restricted source profile')
    if not identity.is_file():
        raise ValueError('Management key file missing')
    source = profiles.validate({k: v for k, v in source.items() if k != '_envelope'})
    pins = {k: source['keys'][k] for k in ('known_hosts', 'linkfusion-server.pem')}
    pins['known_hosts'] = keys.pin(source, pins['known_hosts'])
    if 'PRIVATE KEY' in pins['linkfusion-server.pem']:
        raise ValueError('Expected public server certificate')
    settings = dict(source=dict(source, keys=pins), identity=str(identity.resolve()),
                    label=profiles.identifier(label), adapter=adapter)
    folder = vault()
    folder.mkdir(mode=0o700, exist_ok=True)
    keys.restrict_folder(folder)
    seal(folder/'settings.json', settings)


def bound_proxy(adapter):
    candidates = [(ip, idx) for ip, (idx, name) in network_tasks.interfaces().items() if name == adapter]
    if len(candidates) != 1:
        raise ValueError('Connect the management network: ' + adapter)
    ip, idx = candidates[0]
    helper = (BASE/'client'/'relay_ssh.py').as_posix()
    python = Path(sys.executable).with_name('python.exe').as_posix()
    return f'ProxyCommand="{python}" -B "{helper}" {idx} {ip} %h %p'


class Manager:
    def __init__(self):
        cfg = unseal(vault()/'settings.json')
        self.label = cfg['label']
        self.source = cfg['source']
        self.identity = Path(cfg['identity'])
        self.adapter = cfg['adapter']

    def routes(self, payload):
        return self.request(payload, routing=True)

    def request(self, payload, *, routing=False):
        # The command is constant. User input and public grants travel only on stdin.
        body = json.dumps(payload).encode()
        if len(body) > (1048576 if routing else 32768):
            raise ValueError('Request too large')
        proxy = bound_proxy(self.adapter) if self.adapter else None
        auth = dict(keys=dict(known_hosts=self.source['keys']['known_hosts'],
                              udp_key=keys.read_key(self.identity)))
        with keys.temporary_keys(auth, keys.SSH) as path:
            args = profiles.ssh_args(self.source, path)
            args[0] = str(Path(os.environ['SystemRoot'])/'System32/OpenSSH/ssh.exe')
            args += ['-oConnectTimeout=8', '-oClearAllForwardings=yes']
            if proxy:
                args.extend(['-o', proxy])
            args += ['root@'+self.source['server'], ROUTES if routing else COMMAND]
            if routing:
                return route_request(args, body)
            try:
                result = sp.run(args, input=body, capture_output=True,
                                creationflags=sp.CREATE_NO_WINDOW, timeout=22)
            except sp.TimeoutExpired:
                raise ValueError('SSH timed out. Refresh before retrying.') from None
        try:
            reply = json.loads(result.stdout)
        except ValueError:
            raise ValueError('No admin response. Check SSH access and the relay installation. Refresh before retrying.') from None
        if result.returncode or reply.get('version') != 1:
            raise ValueError(reply.get('error', 'Unsupported relay response'))
        return reply['users']

    def change(self, action, row=None, *, user='', limit=0, expires='', max_links=None):
        args = dict(action=action)
        if action != 'list':
            args['user'] = profiles.identifier(user if action == 'add' else row['user'])
            if action != 'add':
                args['revision'] = row['revision']
            if action in ('add', 'edit'):
                args.update(limit=limit, expires=expires)
                if max_links is not None:
                    args['max_links'] = max_links
            if action in ('add', 'rotate'):
                name = (self.label[:9]+'-'+args['user'][:13]+'-'+secrets.token_hex(4))
                config, _, args['grant'] = issue_access.issue(self.source, args['user'], name)
                # Persist before dispatch. A lost SSH reply cannot strand a new identity.
                seal(key_path(fingerprint(config)), config)
        return self.request(args)

    def store_existing(self, source, row):
        config = profiles.portable({k: v for k, v in source.items() if k != '_envelope'})
        if source['server'] != self.source['server'] or fingerprint(config) != row['id']:
            raise ValueError('Client does not match the relay record')
        seal(key_path(row['id']), config)

    def available(self, row):
        return not row['revoked'] and key_path(row['id']).is_file()

    def config(self, row):
        if not self.available(row):
            raise ValueError('No matching client config on this PC')
        config = unseal(key_path(row['id']))
        if fingerprint(config) != row['id'] or config['profile']['server'] != self.source['server']:
            raise ValueError('Config does not match the selected identity')
        return config

    def text(self, row):
        raw = json.dumps(self.config(row), separators=(',', ':')).encode()
        return profiles.TEXT_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip('=')

    def export(self, row, destination):
        config = self.config(row)
        name = profiles.identifier(config['profile']['name'])
        if destination.resolve().is_relative_to(vault().resolve()):
            raise ValueError('Choose a folder outside the management vault')
        # Give each plaintext export a private directory even under a shared Downloads folder.
        folder = destination/(name+'-'+secrets.token_hex(3))
        folder.mkdir(mode=0o700)
        keys.restrict_folder(folder)
        target = folder/(name+'.linkfusion.json')
        profiles.write_json(target, config, replace=False)
        return target


def route_request(args, body):
    if len(body) > 1048576:
        raise ValueError('Request exceeds 1 MiB')
    try:
        proc = sp.run(args, input=body, capture_output=True,
                      creationflags=sp.CREATE_NO_WINDOW, timeout=50)
    except sp.TimeoutExpired:
        raise ValueError('SSH timeout. Refresh before retrying.') from None
    try:
        reply = json.loads(proc.stdout)
    except ValueError:
        raise ValueError('Check SSH connectivity and the Joker-Blue admin installation.') from None
    if proc.returncode or 'error' in reply:
        raise ValueError(reply.get('error', 'Routing command failed'))
    return reply


class JokerRoutes:
    # Explicit admin-only launcher for installations without a user-management vault.
    def routes(self, payload):
        args = [str(Path(os.environ['SystemRoot'])/'System32/OpenSSH/ssh.exe'),
                '-T', '-oIgnoreUnknown=ListenAddress', '-oBatchMode=yes',
                '-oStrictHostKeyChecking=yes', '-oClearAllForwardings=yes',
                '-oConnectTimeout=8', 'joker-root', ROUTES]
        return route_request(args, json.dumps(payload).encode())


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Initialize the private LinkFusion administrator workspace.')
    parser.add_argument('source')
    parser.add_argument('identity', type=Path)
    parser.add_argument('label')
    parser.add_argument('--adapter', default='')
    args = parser.parse_args()
    setup(profiles.load(args.source), args.identity, args.label, args.adapter)
