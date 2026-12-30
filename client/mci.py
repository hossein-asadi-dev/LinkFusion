"""Public MCI speed tests, always through LinkFusion's HTTP CONNECT proxy."""
import http.client
import json
import os
import re
import threading
import time
from http.cookies import SimpleCookie
from urllib.parse import urlsplit


local = threading.local()
origin = 'speedtest.mci.ir'
mib = 1024 * 1024


def request(proxy, host, path, cancel, *, body=None, headers=None, download=0):
    endpoint = urlsplit(proxy)
    conn = http.client.HTTPSConnection(endpoint.hostname, endpoint.port, timeout=14)
    conn.set_tunnel(host, 443)
    try:
        if cancel.is_set():
            raise InterruptedError()
        start = time.perf_counter()
        conn.request('GET' if body is None else 'POST', path, body=body, headers=headers or {})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f'MCI returned HTTP {response.status}')
        if not download:
            data = response.read(512 * 1024)
        else:
            if response.headers.get_content_type() != 'application/octet-stream':
                raise RuntimeError('Unexpected MCI payload')
            received = 0
            while received <= download:
                if cancel.is_set():
                    raise InterruptedError()
                chunk = response.read(min(65536, download + 1 - received))
                if not chunk:
                    break
                received += len(chunk)
            if received != download:
                raise RuntimeError('Incomplete MCI download')
            data = b''
        return data, response.headers, time.perf_counter() - start
    except http.client.HTTPException as exc:
        raise RuntimeError('MCI proxy transfer failed') from exc
    finally:
        conn.close()


def discover(proxy, cancel):
    page, headers, _ = request(proxy, origin, '/', cancel)
    csrf = re.search(rb'name="csrf-token" content="([^"]+)"', page)
    cookies = SimpleCookie()
    for value in headers.get_all('Set-Cookie', []):
        cookies.load(value)
    if not csrf or not cookies:
        raise RuntimeError('MCI test session unavailable')
    params = {'X-CSRF-TOKEN': csrf[1].decode('ascii'), 'X-Requested-With': 'XMLHttpRequest',
              'Referer': f'https://{origin}/',
              'Cookie': '; '.join(f'{c.key}={c.coded_value}' for c in cookies.values())}
    result, _, _ = request(proxy, origin, '/available', cancel, body=b'', headers=params)
    for service in json.loads(result)['servers']:
        match = re.fullmatch(r'https://(benchmark[0-9]+\.mci\.ir)', service['server'])
        if (match and re.fullmatch(r'payload/[A-Za-z0-9_-]+', service['dlURL'])
                and re.fullmatch(r'available/[A-Za-z0-9_-]+', service['ulURL'])):
            return match[1], service['dlURL'], service['ulURL']
    raise RuntimeError('No supported MCI speed-test server')


def transfer(upload, size, proxy, cancel):
    try:
        # Keep a consistent endpoint for all subsets in this selection run.
        if getattr(local, 'run', None) != (proxy, cancel):
            local.target = discover(proxy, cancel)
            local.run = (proxy, cancel)
        host, down, up = local.target
        if upload:
            result, _, elapsed = request(proxy, host, '/' + up, cancel, body=os.urandom(size),
                                         headers={'Content-Type': 'application/octet-stream'})
            if json.loads(result).get('status') != 200:
                raise RuntimeError('MCI upload not acknowledged')
        else:
            chunks = (size + mib - 1) // mib
            size = chunks * mib
            _, _, elapsed = request(proxy, host, f'/{down}?ckSize={chunks}', cancel, download=size)
        return size * 8e-6 / elapsed
    except (KeyError, TypeError, AttributeError) as exc:
        raise RuntimeError('Unexpected MCI response') from exc
