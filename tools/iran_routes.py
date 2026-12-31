"""Generate a reviewable IPv4 allowlist from the RIPEstat country resource list."""
import ipaddress
import json
from pathlib import Path
import sys
import urllib.request

URL = 'https://stat.ripe.net/data/country-resource-list/data.json?resource=IR&v4_format=prefix'


def generate(raw):
    reply = json.loads(raw)
    if reply['status'] != 'ok' or reply['data_call_name'] != 'country-resource-list':
        raise ValueError('Unexpected RIPEstat response')
    data = reply['data']
    items = [ipaddress.IPv4Network(x) for x in data['resources']['ipv4']]
    networks = list(ipaddress.collapse_addresses(items))
    if len(networks) < 500 or sum(n.num_addresses for n in networks) > 20000000:
        raise ValueError('Unexpected IR coverage, review source')
    return (f"# {URL}\n# IR IPv4 {data['query_time']}\n" +
            ''.join(f'{n}\n' for n in networks))


if __name__ == '__main__':
    with urllib.request.urlopen(URL, timeout=30) as response:
        result = generate(response.read())
    Path(sys.argv[1]).write_text(result, encoding='ascii', newline='\n')
