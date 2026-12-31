"""Linux-only, one process per role. Route names come from the operator."""
import asyncio
import os
from pathlib import Path
import re
import sys
import ipaddress
from bisect import bisect_right


def route(name, directory=Path('/etc/linkfusion-chain')):
    import relay_profiles
    name = relay_profiles.identifier(name)
    config = relay_profiles.read_object(directory / (name + '.json'))
    if set(config) - {'direct_routes', 'direct_routes_file', 'stream_ingest', 'full_tunnel', 'split_dns'} != {'profile', 'protocol', 'fallback_direct', 'udp_port'}:
        raise ValueError('Invalid route fields')
    if type(config.get('stream_ingest', False)) is not bool:
        raise ValueError('Expected boolean stream_ingest')
    if type(config.get('full_tunnel', False)) is not bool:
        raise ValueError('Expected boolean full_tunnel')
    if config['protocol'] != 'udp' or config['fallback_direct'] is not False:
        raise ValueError('Only UDP with fallback_direct=false is supported')
    port = config['udp_port']
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError('Invalid entry UDP port')
    profile = relay_profiles.identifier(config['profile'])
    # Changing the next hop must not silently reuse the previous listener.
    return directory / 'profiles' / (profile + '.json'), f'/run/lf-{name}/{profile}.sock', port


class DirectRoutes:
    """Reload on atomic replacement. Never use stale permissions on parse failure."""
    def __init__(self, path):
        self.path = path
        self.split_dns = None
        self.source = None
        self.version = None
        self.starts = []
        self.ends = []

    def stamp(self):
        return tuple((s.st_ino, s.st_mtime_ns, s.st_size)
                     for p in (self.path, self.source) if p for s in [p.stat()])

    def refresh(self):
        if self.version == self.stamp():
            return
        import relay_profiles
        before = self.path.stat()
        config = relay_profiles.read_object(self.path)
        entries = config.get('direct_routes', [])
        if not isinstance(entries, list):
            raise ValueError('Expected a list of IPv4 prefixes')
        self.source = None
        if 'direct_routes_file' in config:
            filename = config['direct_routes_file']
            if not isinstance(filename, str) or not re.fullmatch(r'[a-zA-Z0-9_-]+\.txt', filename):
                raise ValueError('Invalid route filename')
            self.source = self.path.with_name(filename)
        version = self.stamp()
        if self.source:
            if self.source.stat().st_size > 1024 * 1024:
                raise ValueError('Route list exceeds 1 MiB')
            for line in self.source.read_text(encoding='utf-8-sig').splitlines():
                value = line.partition('#')[0].strip()
                if value:
                    entries.append(value)
        networks = []
        for value in entries:
            if not isinstance(value, str):
                raise ValueError('Expected an IPv4 address or prefix')
            net = ipaddress.IPv4Network(value)
            if not net.prefixlen:
                raise ValueError('Default route is not allowed')
            networks.append(net)
        if (before.st_ino, before.st_mtime_ns, before.st_size) != version[0] or version != self.stamp():
            raise ValueError('Routes changed while loading')
        merged = list(ipaddress.collapse_addresses(networks))
        self.starts = [int(n.network_address) for n in merged]
        self.ends = [int(n.broadcast_address) for n in merged]
        policy = None
        if 'split_dns' in config:
            from split_dns import SplitDNS
            policy = SplitDNS(config['split_dns'])
        self.split_dns = policy
        self.version = version

    def __call__(self, address):
        if address.version != 4:
            return False
        i = bisect_right(self.starts, int(address)) - 1
        return i >= 0 and int(address) <= self.ends[i]


def main(role, name):
    import dual
    profile, path, port = route(name)
    if sys.platform != 'linux' or dual.extended:
        raise ValueError('Linux proxy mode required')
    os.umask(0o077)
    if role == 'exit-client':
        if profile.stat().st_mode & 0o077:
            raise PermissionError('Restrict upstream credentials to the service account')
        os.environ['LINKFUSION_UPSTREAM_PROFILE'] = str(profile)
        os.environ['LINKFUSION_UPSTREAM_SOCKET'] = path
        dual.server = False
        sys.argv = [sys.argv[0]]
    elif role == 'entry':
        dual.direct_routes = DirectRoutes(profile.parent.parent / (name.lower() + '.json'))
        dual.direct_routes.refresh()
        import relay_profiles
        config = relay_profiles.read_object(dual.direct_routes.path)
        dual.stream_ingest = config.get('stream_ingest') is True
        if config.get('full_tunnel') is True:
            dual.enable_full()
        if not dual.direct_routes.starts and not Path(path).is_socket():
            raise ConnectionError('Upstream not ready')
        count = os.environ.get('SSH_ORIGINAL_COMMAND', '')
        if not re.fullmatch('[1-8]', count):
            raise ValueError('Expected link count, relay benchmarks are disabled')
        os.environ.update(LINKFUSION_UDP_PORT=str(port), LINKFUSION_BENCH='0')
        dual.upstream_socket = path
        sys.argv = [sys.argv[0], count]
    else:
        raise ValueError('Invalid role')
    import udp
    try:
        asyncio.run(udp.run())
    except asyncio.CancelledError:
        pass


if __name__ == '__main__':
    main(*sys.argv[1:])
