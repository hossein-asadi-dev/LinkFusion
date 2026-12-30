"""LinkFusion administration over standard input on an existing admin SSH session."""
from datetime import date
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import relay_access as access
import relay_policy as policy

HOME = access.HOME


def registry(auth, clients):
    certs = {access.fingerprint(c): c for c in access.certificates(clients)}
    users = {}
    for line in auth.splitlines():
        if not line.startswith(access.PREFIX):
            continue
        match = re.fullmatch(r'([a-f0-9]{64})" ssh-ed25519 \S+ linkfusion:([a-z][a-z0-9_-]{0,31})',
                             line[len(access.PREFIX):])
        if not match:
            raise ValueError('Malformed named relay key')
        digest, user = match.groups()
        if user in users or digest not in certs:
            raise ValueError('Inconsistent SSH and TLS records')
        users[user] = digest
    return users


def record(digest, limit=0, expires='', revoked=False, max_links=8):
    if type(limit) is not int or not 0 <= limit <= 10**16:
        raise ValueError('Invalid data limit')
    if not isinstance(expires, str) or (expires and (
            date.fromisoformat(expires).isoformat() != expires or expires > '9999-12-30')):
        raise ValueError('Use a UTC date in YYYY-MM-DD format')
    return dict(id=digest, limit=limit, expires=expires, revoked=revoked,
                max_links=policy.link_limit(max_links),
                revision=secrets.token_hex(16))


def init_counter(user):
    folder = HOME/'usage'
    folder.mkdir(mode=0o755, exist_ok=True)
    with (folder/user).open('xb') as stream:
        stream.write(bytes(policy.RECORD.size))
        if os.name == 'posix':
            import pwd
            os.fchown(stream.fileno(), 0, pwd.getpwnam('linkfusion').pw_gid)
            os.fchmod(stream.fileno(), 0o660)


def report(users):
    rows = []
    for user, data in sorted(users.items()):
        stats = policy.usage(HOME, user, data['limit'])
        until = policy.deadline(data['expires'])
        status = ('Revoked' if data['revoked'] else
                  'Expired' if until and time.time() >= until else
                  'Limit reached' if stats['capped'] else
                  'Online' if stats['online'] else 'Offline')
        row = dict(user=user, **data, **stats, status=status)
        row['max_links'] = policy.link_limit(data.get('max_links', 8))
        rows.append(row)
    return dict(version=1, users=rows)


def handle(request, *, bootstrap=False):
    """Caller holds the same exclusive lock as the original management CLI."""
    path = HOME/'users.json'
    auth_path, bundle_path = HOME/'.ssh'/'authorized_keys', HOME/'clients.pem'
    auth, pem = auth_path.read_text(), bundle_path.read_text()
    active = registry(auth, pem)
    if bootstrap:
        if path.exists():
            raise ValueError('Policy already installed')
        users = {u: record(digest) for u, digest in active.items()}
        for name in users:
            init_counter(name)
        access.replace(path, json.dumps(users))
        return report(users)
    users = json.loads(path.read_text())
    if active != {u: row['id'] for u, row in users.items() if not row['revoked']}:
        raise ValueError('Inconsistent policy and relay records. Check the relay backup.')
    action = request['action']
    if action == 'list':
        return report(users)
    user = request['user']
    if not isinstance(user, str) or not re.fullmatch('[a-z][a-z0-9_-]{0,31}', user):
        raise ValueError('Invalid user identifier')
    previous = users.get(user)
    if action == 'add':
        if previous:
            raise ValueError('Name already used. Regenerate this user instead.')
    elif action in ('revoke', 'rotate', 'edit'):
        if not previous or previous['revision'] != request['revision']:
            raise ValueError('Server record changed. Refresh and retry.')
        if previous['revoked'] and action != 'rotate':
            raise ValueError('User already revoked')
    else:
        raise ValueError('Unsupported action')
    updated, clients = auth, pem
    if action in ('revoke', 'rotate') and not previous['revoked']:
        updated, clients = access.modify(auth, pem, user)
    if action in ('add', 'rotate'):
        grant = request['grant']
        if not isinstance(grant, dict):
            raise ValueError('Expected public credentials')
        updated, clients = access.modify(updated, clients, user, grant)
        digest = registry(updated, clients)[user]
        if previous and digest == previous['id']:
            raise ValueError('Generate a new identity')
    else:
        digest = previous['id']
    settings = request if action in ('add', 'edit') else previous
    maximum = settings.get('max_links', (previous or {}).get('max_links', 8))
    users[user] = record(digest, settings['limit'], settings['expires'], action == 'revoke', maximum)
    if action == 'add':
        init_counter(user)
    # The policy is the final authorization gate. Uncommitted new keys fail closed.
    try:
        if updated != auth:
            access.replace(auth_path, updated)
            access.replace(bundle_path, clients)
        access.replace(path, json.dumps(users))
    except BaseException:
        if updated != auth:
            access.replace(auth_path, auth)
            access.replace(bundle_path, pem)
        if action == 'add':
            (HOME/'usage'/user).unlink()
        raise
    return report(users)


def main():
    import fcntl
    if os.getuid() != 0:
        raise PermissionError('Use the management account')
    request = json.loads(sys.stdin.buffer.read(32769))
    with open('/run/linkfusion-access.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return handle(request)


if __name__ == '__main__':
    try:
        print(json.dumps(main()))
    except (OSError, KeyError, TypeError, ValueError, IndexError) as error:
        print(json.dumps(dict(error=str(error)[:160])))
        sys.exit(1)
