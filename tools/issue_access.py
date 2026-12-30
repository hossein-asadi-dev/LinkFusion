"""Issue a standalone LinkFusion client config and a public relay grant."""
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
import config_keys
import relay_profiles as profiles


def issue(source, user, name, *, separate_activation=False):
    user = profiles.identifier(user)
    if source['launcher'] != 'restricted' or source['user'] != 'linkfusion':
        raise ValueError('Use a restricted LinkFusion relay.')
    ssh = ed25519.Ed25519PrivateKey.generate()
    tls = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'lf-' + user)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(tls.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=10)).not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .sign(tls, hashes.SHA256()).public_bytes(ser.Encoding.PEM).decode())
    public = ssh.public_key().public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH).decode()
    files = {k: source['keys'][k] for k in ('known_hosts', 'linkfusion-server.pem')}
    files['udp_key'] = ssh.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.OpenSSH,
                                         ser.NoEncryption()).decode()
    files['linkfusion-client.key'] = tls.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8,
                                                ser.NoEncryption()).decode()
    files['linkfusion-client.pem'] = cert
    data = {k: v for k, v in source.items() if k not in ('keys', '_envelope')}
    data.update(name=name, keys=files)
    data = config_keys.validate(profiles.validate(data))
    if separate_activation:
        config, activation = config_keys.split_config(data)
    else:
        config, activation = profiles.portable(data), None
    return config, activation, dict(user=user, ssh=public, certificate=cert)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', help='Installed profile name, or a template JSON path with --pins')
    parser.add_argument('--pins', type=Path, help='First setup: folder with verified known_hosts and linkfusion-server.pem')
    parser.add_argument('user')
    parser.add_argument('name', help='New profile name')
    parser.add_argument('out', type=Path, help='Parent directory for the private client folder')
    parser.add_argument('--separate-activation', action='store_true',
                        help='Require a separate .lfkey file during import')
    args = parser.parse_args()
    name = profiles.identifier(args.name)
    if args.pins:
        source = profiles.validate(profiles.read_object(Path(args.source)))
        if 'keys' in source:
            raise ValueError('Use a template without credentials.')
        source['keys'] = {key: config_keys.read_key(args.pins/key)
                          for key in ('known_hosts', 'linkfusion-server.pem')}
    else:
        source = profiles.load(args.source)
    config, activation, grant = issue(source, args.user, name,
                                      separate_activation=args.separate_activation)
    folder = profiles.root()/'issued'/name
    target = args.out/name/(name+'.linkfusion.json')
    if target.parent.exists() or folder.exists() or profiles.saved_path(name).exists():
        raise ValueError('Use a fresh name. Existing identities are never overwritten.')
    target.parent.mkdir(mode=0o700)
    config_keys.restrict_folder(target.parent)
    folder.mkdir(parents=True, mode=0o700)
    config_keys.restrict_folder(folder)
    if activation is not None:
        with (folder/(name+'.lfkey')).open('x', encoding='ascii') as out:
            out.write(activation)
    profiles.write_json(folder/'grant.json', grant, replace=False)
    profiles.write_json(target, config, replace=False)
    print('Private client config:', target)
    if activation is not None:
        print('Separate activation key:', folder/(name+'.lfkey'))
    print('Public grant for the relay administrator:', folder/'grant.json')


if __name__ == '__main__':
    main()
