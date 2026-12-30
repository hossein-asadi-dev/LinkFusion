"""Protect portable configs with a passphrase and installed configs with user DPAPI."""
import base64
import ctypes
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import tempfile

from cryptography import x509
from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

FORMAT = 'LinkFusion/1'
ACTIVATED = 'LinkFusion/activation/1'
SSH = ('udp_key', 'known_hosts')
TLS = ('linkfusion-client.pem', 'linkfusion-client.key', 'linkfusion-server.pem')
FILES = SSH + TLS


def normalize_files(files):
    """Accept an older complete TLS triplet with a common installation prefix."""
    fields = files.keys() - set(SSH)
    if len(fields) == 3 and fields != set(TLS):
        prefix = next((k[:-11] for k in fields if isinstance(k, str) and k.endswith('-client.pem')), '')
        if re.fullmatch(r'[a-z][a-z0-9-]{0,31}', prefix):
            aliases = {key.replace('linkfusion-', prefix + '-', 1): key for key in TLS}
            if fields == aliases.keys():
                return {aliases.get(k, k): v for k, v in files.items()}
    return files.copy()


def server_name(data):
    """Read the identity from the pinned local certificate, never from the peer."""
    cert = x509.load_pem_x509_certificate(data['keys'][TLS[2]].encode())
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        names = san.value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        names = []
    if len(names) == 1 and re.fullmatch(r'[a-z][a-z0-9-]{0,31}-server', names[0]):
        return names[0]
    return 'linkfusion-server'


def encode(data):
    return base64.b64encode(data).decode('ascii')


def pack(data, password):
    if not password or len(password) < 12:
        raise ValueError('Choose a passphrase of at least 12 characters.')
    salt, nonce = os.urandom(16), os.urandom(12)
    cipher = portable_cipher(password, salt)
    sealed = cipher.encrypt(nonce, json.dumps(data).encode(), FORMAT.encode())
    return dict(format=FORMAT, payload=encode(salt + nonce + sealed))


def split_config(data):
    """The public envelope and its separate random activation file form one credential."""
    secret = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    sealed = AESGCM(secret).encrypt(nonce, json.dumps(data).encode(), ACTIVATED.encode())
    return dict(format=ACTIVATED, payload=encode(nonce + sealed)), encode(secret)


def activate(envelope, activation):
    try:
        secret = base64.b64decode(activation.strip(), validate=True)
        sealed = base64.b64decode(envelope['payload'], validate=True)
        if len(secret) != 32 or len(sealed) < 28:
            raise ValueError()
        raw = AESGCM(secret).decrypt(sealed[:12], sealed[12:], ACTIVATED.encode())
        return json.loads(raw)
    except (InvalidTag, ValueError, TypeError, RecursionError, AttributeError):
        raise ValueError('Wrong activation file or damaged config.') from None


def portable_cipher(password, salt):
    return AESGCM(Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode()))


def unpack(data, password):
    if set(data) != {'format', 'payload'} or data['format'] != FORMAT:
        raise ValueError('Unsupported config format.')
    try:
        raw = base64.b64decode(data['payload'], validate=True)
        if len(raw) < 44:
            raise ValueError()
        cipher = portable_cipher(password, raw[:16])
        return json.loads(cipher.decrypt(raw[16:28], raw[28:], FORMAT.encode()))
    except (InvalidTag, ValueError, TypeError, RecursionError):
        raise ValueError('Incorrect passphrase or damaged config.') from None


class Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.c_void_p)]


def dpapi(raw, decrypt=False):
    source = ctypes.create_string_buffer(raw)
    blob = Blob(len(raw), ctypes.addressof(source))
    result = Blob()
    crypt = ctypes.windll.crypt32
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    # CRYPTPROTECT_UI_FORBIDDEN, scoped to the current Windows user.
    if not operation(ctypes.byref(blob), None, None, None, None, 1, ctypes.byref(result)):
        raise ValueError('Cannot access this Windows user’s config. Import the portable copy again.')
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


def read_key(path):
    with path.open('rb') as source:
        raw = source.read(32769)
    if not raw or len(raw) > 32768 or b'\0' in raw:
        raise ValueError(f'Invalid or oversized {path.name} (32 KB maximum).')
    return raw.decode('utf-8-sig').replace('\r\n', '\n').strip() + '\n'


def folder_keys(folder):
    files = {}
    for key in FILES:
        path = (folder / 'auth' if key in TLS else folder) / key
        if path.is_file():
            files[key] = read_key(path)
    return files


def pin(data, text):
    host = data['server'] if data['ssh_port'] == 22 else f"[{data['server']}]:{data['ssh_port']}"
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 3 and host in fields[0].split(','):
            public = ' '.join(fields[1:3])
            try:
                serialization.load_ssh_public_key(public.encode())
            except (ValueError, UnsupportedAlgorithm):
                break
            return f'{host} {public}\n'
    raise ValueError(f'Provide a known_hosts entry for {host} with a verified host key.')


def validate(data):
    keys = data.get('keys', {})
    if not isinstance(keys, dict) or set(keys) - set(FILES):
        raise ValueError('Unexpected credential fields.')
    for value in keys.values():
        if not isinstance(value, str) or not value.strip() or len(value.encode()) > 32768 or '\0' in value:
            raise ValueError('Invalid credential data.')
    for group in (SSH, TLS):
        if any(k in keys for k in group) and not all(k in keys for k in group):
            raise ValueError('Supply all files in this group: ' + ', '.join(group))
    if SSH[0] in keys:
        raw = keys['udp_key'].encode()
        loader = (serialization.load_ssh_private_key if raw.startswith(b'-----BEGIN OPENSSH')
                  else serialization.load_pem_private_key)
        try:
            private = loader(raw, password=None)
            private.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
        except (ValueError, TypeError, UnsupportedAlgorithm, AttributeError):
            raise ValueError('Select an unencrypted SSH client key for the relay.') from None
        keys['known_hosts'] = pin(data, keys['known_hosts'])
    if TLS[0] in keys:
        for cert in ('linkfusion-server.pem', 'linkfusion-client.pem'):
            if 'PRIVATE KEY' in keys[cert]:
                raise ValueError('Certificate files must not include private keys.')
        tls_context(data)
    return data


def restrict_folder(folder):
    if os.name == 'nt':
        system = Path(os.environ['SystemRoot']) / 'System32'
        opts = dict(creationflags=subprocess.CREATE_NO_WINDOW, stderr=subprocess.DEVNULL)
        try:
            user = subprocess.check_output([system/'whoami.exe', '/user', '/fo', 'csv', '/nh'], **opts)
            sid = re.search(rb'S-1-[0-9-]+', user)
            if not sid:
                raise ValueError('Cannot identify the Windows user.')
            # Python 3.13 adds an explicit OWNER RIGHTS ACE for mode 0700.
            # Windows OpenSSH rejects it even on a private temp directory.
            subprocess.check_call([system/'icacls.exe', str(folder), '/inheritance:r', '/grant:r',
                                   '*'+sid[0].decode()+':(OI)(CI)F', '/remove:g', '*S-1-3-4'],
                                  stdout=subprocess.DEVNULL, **opts)
        except subprocess.CalledProcessError:
            raise ValueError('Cannot restrict access to private keys.') from None


@contextmanager
def temporary_keys(data, group):
    # OpenSSH and SSLContext.load_cert_chain need filenames during authentication.
    with tempfile.TemporaryDirectory(prefix='lf-auth-', dir=os.getenv('LINKFUSION_KEY_TEMP')) as name:
        folder = Path(name)
        restrict_folder(folder)
        for key in group:
            with (folder/key).open('xb') as out:
                out.write(data['keys'][key].encode())
        yield folder


def tls_context(data):
    try:
        with temporary_keys(data, TLS) as folder:
            ctx = ssl.create_default_context(cafile=str(folder/'linkfusion-server.pem'))
            ctx.minimum_version = ssl.TLSVersion.TLSv1_3
            ctx.load_cert_chain(folder/'linkfusion-client.pem', folder/'linkfusion-client.key', password=b'')
            return ctx
    except ssl.SSLError:
        raise ValueError('Invalid MPTCP certificates or mismatched client key.') from None
