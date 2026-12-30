"""Root-only administration of a restricted relay's SSH and TLS allowlists."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

HOME = Path('/opt/linkfusion')
AUTH = HOME/'.ssh'/'authorized_keys'
CLIENTS = HOME/'clients.pem'
PREFIX = 'restrict,command="/opt/linkfusion/start-restricted '


def fingerprint(cert):
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def certificates(pem):
    return x509.load_pem_x509_certificates(pem.encode()) if pem.strip() else []


def modify(authorized, pem, user, grant=None):
    if not re.fullmatch('[a-z][a-z0-9_-]{0,31}', user):
        raise ValueError('Invalid user identifier')
    lines = authorized.splitlines()
    certs = certificates(pem)
    tag = ' linkfusion:' + user
    matches = [line for line in lines if line.startswith(PREFIX) and line.endswith(tag)]
    if grant is not None:
        if matches or grant['user'] != user or set(grant) != {'user','ssh','certificate'}:
            raise ValueError('Duplicate user or invalid grant')
        key = serialization.load_ssh_public_key(grant['ssh'].encode())
        if not isinstance(key, ed25519.Ed25519PublicKey):
            raise ValueError('Expected an Ed25519 public key')
        ssh = key.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
        if any(ssh.split()[1] in line.split() for line in lines):
            raise ValueError('This SSH identity is already registered')
        cert, = certificates(grant['certificate'])
        cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        if (len(cn) != 1 or cn[0].value != 'lf-' + user or
                cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca or
                ExtendedKeyUsageOID.CLIENT_AUTH not in cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value):
            raise ValueError('Invalid client certificate')
        digest = fingerprint(cert)
        if any(fingerprint(c) == digest for c in certs):
            raise ValueError('Already registered certificate')
        lines.append(PREFIX + digest + '" ' + ssh + tag)
        certs.append(cert)
    else:
        if len(matches) != 1:
            raise ValueError('Expected one registered identity for this user')
        digest = matches[0][len(PREFIX):].split('"')[0]
        if sum(fingerprint(c) == digest for c in certs) != 1:
            raise ValueError('SSH and TLS records do not match')
        lines.remove(matches[0])
        certs = [c for c in certs if fingerprint(c) != digest]
    return ''.join(line + '\n' for line in lines), ''.join(
        c.public_bytes(serialization.Encoding.PEM).decode() for c in certs)


def replace(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', delete=False) as out:
        temp = Path(out.name)
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    try:
        temp.chmod(0o644)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def apply(user, grant=None):
    import fcntl
    if os.getuid() != 0:
        raise PermissionError('Run as root')
    with open('/run/linkfusion-access.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (HOME/'users.json').exists():
            sys.path.insert(0, str(HOME))
            import relay_admin
            if grant is not None:
                relay_admin.handle(dict(action='add', user=user, grant=grant, expires='', limit=0))
            else:
                row = json.loads((HOME/'users.json').read_text()).get(user)
                if not row:
                    raise ValueError('Unknown user')
                relay_admin.handle(dict(action='revoke', user=user, revision=row['revision']))
            return
        old = AUTH.read_text(), CLIENTS.read_text()
        auth, clients = modify(*old, user, grant)
        replace(AUTH, auth)
        try:
            replace(CLIENTS, clients)
        except Exception:
            replace(AUTH, old[0])
            raise


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action', choices=['add','revoke'])
    cli.add_argument('user')
    args = cli.parse_args()
    apply(args.user, json.load(sys.stdin) if args.action == 'add' else None)
    print('Updated SSH and MPTCP access for', args.user)
