import os,pathlib,datetime
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import sys
if '--server' in sys.argv:
 p=pathlib.Path('/etc/linkfusion-mpt-link')
 names=['linkfusion-server']
 os.umask(0o077)
else:
 sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'client'))
 import relay_profiles
 if not os.getenv('LINKFUSION_RELAY'):raise SystemExit('Set LINKFUSION_RELAY to a config name.')
 key_name=relay_profiles.identifier(os.environ['LINKFUSION_RELAY'])
 p=relay_profiles.root()/key_name/'auth'
 names=['linkfusion-client']
p.mkdir(parents=True,exist_ok=True)
for name in names:
 if (p/(name+'.pem')).exists():continue
 key=ec.generate_private_key(ec.SECP256R1())
 dn=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)])
 now=datetime.datetime.now(datetime.timezone.utc)
 cert=x509.CertificateBuilder().subject_name(dn).issuer_name(dn).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(days=1)).not_valid_after(now+datetime.timedelta(days=730)).add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]),critical=False).add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True).add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()),critical=False).add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False).sign(key,hashes.SHA256())
 (p/(name+'.pem')).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
 (p/(name+'.key')).write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
