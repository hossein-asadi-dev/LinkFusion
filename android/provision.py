"""Provision a single authorized development phone, using its Keystore public key."""
import os
import base64
from pathlib import Path
import subprocess as sp
import sys
import json
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'client'))
import relay_profiles


def main():
    if sp.check_output(['adb','get-state']).strip() != b'device':
        raise SystemExit('Authorize one phone first')
    if sp.check_output(['adb','shell','getprop','ro.product.model']).strip() != b'2311DRK48G':
        raise SystemExit('Unexpected phone')
    base = ['adb', 'exec-out', 'run-as', 'io.linkfusion']
    public = serialization.load_der_public_key(sp.check_output(base+['cat','files/device.der']))
    if not isinstance(public, rsa.RSAPublicKey) or public.key_size != 2048:
        raise SystemExit('Invalid device key')
    name = sys.argv[1] if len(sys.argv)>1 else 'joker-blue'
    if name == 'joker':
        import config_keys
        folder = Path(os.environ['LOCALAPPDATA'])/'LinkFusion'/'joker'
        profile = dict(name=name, server=config_keys.read_key(folder/'server.txt').strip(),
                       user='linkfusion', ssh_port=22, udp_port=19052, launcher='restricted',
                       keys={k:config_keys.read_key(folder/k) for k in ('known_hosts','udp_key')})
    elif name == 'joker-blue':
        profile = relay_profiles.connection(name,'UDP')
    else:
        raise SystemExit('Unknown profile')
    fields = ('name','server','launcher','user','ssh_port','udp_port')
    only_udp = {k:profile[k] for k in fields}
    only_udp['gaming'] = profile.get('gaming', True)
    only_udp['keys'] = {k:profile['keys'][k] for k in ('known_hosts','udp_key')}
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    header = public.encrypt(key, padding.OAEP(padding.MGF1(hashes.SHA1()),hashes.SHA256(),None))
    blob = header + nonce + AESGCM(key).encrypt(nonce,json.dumps(only_udp).encode(),b'linkfusion.device.v1')
    sp.run(['adb','shell','-T','run-as','io.linkfusion','sh','-c',
            "'umask 077; base64 -d > files/profile.tmp'"],input=base64.b64encode(blob)+b'\n',check=True)
    if sp.check_output(base+['cat','files/profile.tmp']) != blob:
        raise SystemExit('Incomplete encrypted transfer')
    sp.run(['adb','shell','run-as','io.linkfusion','mv','files/profile.tmp',f'files/{name}.enc'],check=True)
    print('Encrypted profile delivered to private app storage.')


if __name__ == '__main__':
    main()
