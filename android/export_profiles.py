"""Create local, two-part Android imports without contacting a phone."""
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / 'client'))
import config_keys as keys
import relay_profiles as profiles


def export(folder):
    folder.mkdir(parents=True, exist_ok=False)
    activation = folder / 'activation'
    activation.mkdir()
    for name in ('joker', 'joker-blue'):
        if name == 'joker':
            root = profiles.root() / 'joker'
            source = dict(name=name, server=keys.read_key(root / 'server.txt').strip(),
                          udp_port=19052, keys=keys.folder_keys(root))
        else:
            source = profiles.connection(name, 'UDP')
        profile = profiles.validate({k: source[k] for k in
            ('name', 'server', 'launcher', 'user', 'ssh_port', 'udp_port') if k in source})
        profile['gaming'] = True
        profile['keys'] = {k: source['keys'][k] for k in keys.SSH}
        keys.validate(profile)
        envelope, secret = keys.split_config(profile)
        config = folder / (name + '.json')
        key = activation / (name + '.lfkey')
        config.write_text(json.dumps(envelope), encoding='ascii')
        key.write_text(secret, encoding='ascii')
        restored = profiles.read(config, activation=key.read_text(encoding='ascii'))
        if restored.pop('_envelope') != envelope or restored != profile:
            raise ValueError('Export verification failed')
        print(name, 'verified')


if __name__ == '__main__':
    export(here / 'build' / 'profiles')
