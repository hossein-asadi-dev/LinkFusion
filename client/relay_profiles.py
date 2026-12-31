"""Local relay catalog and portable connection configs."""
import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import tempfile

import config_keys as keys

LAUNCHERS = ('restricted', 'system', 'classic')
PORTS = dict(udp_port=42002, mptcp_port=42001, ssh_port=22)
LIMIT = 512 * 1024
TEXT_PREFIX = 'linkfusion://'
PLAIN_FORMAT = 'LinkFusion/plain/1'


def root():
    return Path(os.environ['LOCALAPPDATA']) / 'LinkFusion'


def identifier(name):
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,31}', name):
        raise ValueError('Use a letter followed by up to 31 letters, digits, - or _.')
    if re.fullmatch(r'con|aux|prn|nul|com[0-9]|lpt[0-9]|profiles', name.lower()):
        raise ValueError('Reserved Windows filename.')
    return name.lower()


def validate(data):
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object.')
    if 'relay' in data:
        raise ValueError('Legacy alias. Use Profiles → Load installed folder to create a config.')
    if set(data) - {'name', 'server', 'user', 'launcher', 'speed_test', 'keys', 'gaming', *PORTS}:
        raise ValueError('Unknown config field.')
    name = identifier(data.get('name'))
    if not isinstance(data.get('server'), str):
        raise ValueError('A server IPv4 address is required.')
    address = str(ipaddress.IPv4Address(data['server']))
    settings = dict(name=name, server=address)
    if 'gaming' in data:
        if type(data['gaming']) is not bool:
            raise ValueError('Expected boolean gaming capability.')
        settings['gaming'] = data['gaming']
    for key, default in PORTS.items():
        value = data.get(key, default)
        if type(value) is not int or not 1 <= value <= 65535:
            raise ValueError(f'Invalid {key}. Use an integer from 1 to 65535.')
        settings[key] = value
    user = data.get('user', 'linkfusion')
    if not isinstance(user, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{0,63}', user):
        raise ValueError('Invalid SSH username.')
    settings.update(user=user, launcher=data.get('launcher', 'restricted'),
                    speed_test=data.get('speed_test', 'Cloudflare'))
    if settings['launcher'] not in LAUNCHERS or settings['speed_test'] not in ('Cloudflare', 'MCI'):
        raise ValueError('Invalid relay launcher or speed test provider.')
    if 'keys' in data:
        if not isinstance(data['keys'], dict):
            raise ValueError('Invalid credentials.')
        settings['keys'] = keys.normalize_files(data['keys'])
    return settings


def modes(data):
    files = data.get('keys', {})
    result = []
    if all(k in files for k in keys.SSH):
        result.append('UDP')
        if data['launcher'] == 'classic':
            result.append('SSH')
    if all(k in files for k in keys.TLS):
        result.append('MPTCP')
    return result


def connection(name, mode):
    data = load(name)
    if mode not in modes(data):
        raise ValueError('Missing credentials for this mode. Edit the config or import a complete one.')
    return data


def read_object(path):
    with path.open('rb') as source:
        raw = source.read(LIMIT+1)
    return parse_object(raw)


def parse_object(raw):
    if len(raw) > LIMIT:
        raise ValueError('Config exceeds 512 KB.')
    try:
        data = json.loads(raw.decode('utf-8-sig'))
    except (ValueError, RecursionError):
        raise ValueError('Invalid LinkFusion JSON.') from None
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object.')
    return data


def decode_config(data, password=None, activation=None):
    if data.get('format') == keys.ACTIVATED:
        if set(data) != {'format', 'payload'} or not isinstance(data['payload'], str):
            raise ValueError('Invalid activation config.')
        if activation is None:
            raise ValueError('Select the separate .lfkey activation file for this config.')
        secret = activation() if callable(activation) else activation
        settings = keys.activate(data, secret)
    elif data.get('format') == PLAIN_FORMAT:
        if set(data) != {'format', 'profile'}:
            raise ValueError('Invalid portable config.')
        settings = data['profile']
    elif data.get('format') == keys.FORMAT:
        password = password() if callable(password) else password
        if password is None:
            raise ValueError('A passphrase is required to open this config.')
        settings = keys.unpack(data, password)
    elif 'keys' in data or 'protected' in data:
        raise ValueError('Use a portable config exported from Profiles.')
    else:
        return validate(data)
    settings = keys.validate(validate(settings))
    if not modes(settings):
        raise ValueError('The config contains no usable credentials.')
    if data.get('format') == keys.ACTIVATED:
        settings['_envelope'] = data
    return settings


def read(path, password=None, activation=None):
    return decode_config(read_object(path), password, activation)


def portable(data):
    if not modes(data):
        raise ValueError('Add SSH or MPTCP credentials before exporting a portable config.')
    return data.get('_envelope') or dict(format=PLAIN_FORMAT, profile=data)


def export_text(name):
    raw = json.dumps(portable(load(name)), separators=(',', ':')).encode()
    return TEXT_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip('=')


def import_text(text, password=None, activation=None):
    if not isinstance(text, str) or len(text) > LIMIT:
        raise ValueError('Supply one config up to 512 KB.')
    text = text.strip().lstrip(chr(0xfeff)).strip()
    if text.startswith(TEXT_PREFIX):
        encoded = ''.join(text[len(TEXT_PREFIX):].split())
        if not re.fullmatch(r'[A-Za-z0-9_-]+={0,2}', encoded):
            raise ValueError('Invalid LinkFusion text.')
        try:
            raw = base64.b64decode(encoded + '=' * (-len(encoded) % 4), altchars=b'-_', validate=True)
        except ValueError:
            raise ValueError('Invalid LinkFusion text.') from None
    else:
        raw = text.encode('utf8')
    return install(decode_config(parse_object(raw), password, activation))


def saved_path(name):
    return root() / 'profiles' / (identifier(name) + '.json')


def load(name):
    name = identifier(name)
    data = read_object(saved_path(name))
    envelope = None
    if set(data) == {'protected'}:
        if not isinstance(data['protected'], str):
            raise ValueError('Damaged local config.')
        data = json.loads(keys.dpapi(base64.b64decode(data['protected'], validate=True), decrypt=True))
        envelope = data.pop('_envelope', None)
    elif 'keys' in data:
        raise ValueError('Unprotected credentials in local profile.')
    settings = validate(data)
    if envelope:
        settings['_envelope'] = envelope
    if settings['name'] != name:
        raise ValueError('Profile name must match its saved filename.')
    return settings


def write_json(path, data, replace=True):
    out = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='utf8')
    temp = Path(out.name)
    try:
        with out:
            json.dump(data, out, indent=2)
        if replace:
            temp.replace(path)
        else:
            try:
                # Windows rename is atomic and refuses to replace an existing config.
                if os.name == 'nt':
                    temp.rename(path)
                else:
                    os.link(temp, path)
            except FileExistsError:
                raise ValueError('Profile already exists. Choose a different name.') from None
    finally:
        temp.unlink(missing_ok=True)


def save(data, original=None):
    data = dict(data)
    envelope = data.pop('_envelope', None)
    settings = keys.validate(validate(data))
    if envelope:
        settings['_envelope'] = envelope
    name = settings['name']
    target = saved_path(name)
    target.parent.mkdir(parents=True, exist_ok=True)
    if original is not None:
        original = identifier(original)
        if '_envelope' in load(original):
            raise ValueError('Activated configs are read-only. Import a replacement instead.')
    if settings.get('keys'):
        raw = json.dumps(settings).encode()
        settings = dict(protected=keys.encode(keys.dpapi(raw)))
    write_json(target, settings, replace=name == original)
    if original and original != name:
        try:
            saved_path(original).unlink()
        except OSError:
            target.unlink()
            raise
    return name


def delete(name):
    saved_path(name).unlink()


def export_file(name, path, password=None, *, plain=False):
    data = load(name)
    target = Path(path)
    if target.suffix.lower() != '.json':
        raise ValueError('Choose a .json filename.')
    if target.resolve().is_relative_to((root() / 'profiles').resolve()):
        raise ValueError('Export outside the saved profiles folder.')
    if plain:
        if password is not None:
            raise ValueError('Choose one export format.')
        data = portable(data)
    elif password is None:
        data.pop('keys', None)
        data.pop('_envelope', None)
    else:
        if '_envelope' in data:
            raise ValueError('Export the activation config without a password instead.')
        portable(data)
        data = keys.pack(data, password)
    write_json(target, data)


def import_file(path, password=None, activation=None):
    return install(read(Path(path), password, activation))


def install(data):
    name = data['name']
    if saved_path(name).exists() and load(name) == data:
        return name
    return save(data)


def names():
    custom = []
    for path in (root() / 'profiles').glob('*.json'):
        try:
            custom.append(load(path.stem)['name'].title())
        except (ValueError, OSError):
            continue
    return sorted(custom)


def selected(args, password=None, activation=None):
    if '--profile' in args:
        arg = args[args.index('--profile') + 1:][:1]
        if not arg:
            raise ValueError('Supply a profile name or JSON path.')
        name = import_file(arg[0], password, activation) if arg[0].lower().endswith('.json') else arg[0]
    elif os.getenv('LINKFUSION_RELAY'):
        name = os.environ['LINKFUSION_RELAY']
    else:
        saved = root() / 'selected.txt'
        name = saved.read_text().strip() if saved.exists() else ''
        if not name or not saved_path(name).exists():
            return ''
    return load(name)['name'].title()


def remember(name):
    root().mkdir(parents=True, exist_ok=True)
    (root() / 'selected.txt').write_text(identifier(name) if name else '', encoding='ascii')


def ssh_args(data, directory):
    return ['ssh', '-T', '-F', 'none', '-oBatchMode=yes', '-oIdentitiesOnly=yes',
            '-oIdentityAgent=none', '-oStrictHostKeyChecking=yes', '-oGlobalKnownHostsFile=none',
            '-o', f'UserKnownHostsFile="{directory.as_posix()}/known_hosts"',
            '-p', str(data['ssh_port']), '-i', str(directory/'udp_key')]


def udp_command(data, count, benchmark):
    command = str(count)
    if data['launcher'] == 'classic':
        return 'cd ~/.local/linkfusion-quic && exec nice -n 12 kenv/bin/python -u directional/udp.py ' + command
    if data['launcher'] == 'system':
        command = '/opt/linkfusion/start-udp ' + command
    return command + (' --relay-test' if benchmark else '')


def check_link_reply(reply):
    match = re.fullmatch(rb'LIMIT ([1-8])\n', reply)
    if match:
        maximum = int(match[1])
        unit = 'link' if maximum == 1 else 'links'
        raise ValueError(f'Config limit: {maximum} {unit} total. Select fewer links or close the other session.')
