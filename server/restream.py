"""On-demand RTMP relay. Control EOF tears down both destinations."""
import asyncio as a
import json
import os
from pathlib import Path
import re
import ssl
import sys
import tempfile

APARAT = 'rtmp.cdn.asset.aparat.com'
YOUTUBE = 'x.rtmps.youtube.com'


def config(data, test):
    if not re.fullmatch('[a-f0-9]{48}', data['app']):
        raise ValueError('Invalid input')
    for key in ('aparat', 'youtube'):
        if not re.fullmatch(r'[A-Za-z0-9_.?=&%/-]{1,512}', data[key]):
            raise ValueError('Unsupported stream key format')
    sinks = ''
    if test:
        sinks = """
        server {
            listen 127.0.0.1:19443;
            application event { live on; record all; record_path /TEST/aparat; }
            application live2 { live on; record all; record_path /TEST/youtube; }
        }"""
    return f"""
load_module /opt/lf-stream/ngx_rtmp_module.so;
daemon off;
master_process off;
worker_processes 1;
error_log /dev/null emerg;
pid nginx.pid;
events {{ worker_connections 128; }}
rtmp {{
    access_log off;
    server {{
        listen 127.0.0.1:19440;
        timeout 15s;
        application {data['app']} {{
            live on;
            record off;
            deny play all;
            push_reconnect 3s;
            push rtmp://127.0.0.1:19441/event tcUrl=rtmp://{APARAT}:443/event playPath={data['aparat']};
            push rtmp://127.0.0.1:19442/live2 tcUrl=rtmps://{YOUTUBE}:443/live2 playPath={data['youtube']};
        }}
    }}
    {sinks}
}}
"""


async def dial(index, test):
    if test:
        return await a.open_connection('127.0.0.1', 19443)
    if index == 0:
        return await a.open_connection(APARAT, 443, family=2)
    r, w = await a.open_unix_connection('/run/lf-joker-blue/blue.sock')
    try:
        w.write(f'CONNECT {YOUTUBE}:443 HTTP/1.1\r\nHost: {YOUTUBE}:443\r\n\r\n'.encode())
        await w.drain()
        if not (await r.readuntil(b'\r\n\r\n')).startswith(b'HTTP/1.1 200 '):
            raise ConnectionError()
        await w.start_tls(ssl.create_default_context(), server_hostname=YOUTUBE)
        return r,w
    except BaseException:
        w.close()
        raise


async def pump(r, w, sample=None):
    while chunk := await r.read(65536):
        if sample is not None and len(sample)<16384:
            sample.extend(chunk[:16384-len(sample)])
        w.write(chunk)
        await a.wait_for(w.drain(), 12)


async def bridge(r, w, index, test, samples):
    remote = None
    tasks = []
    try:
        reader, remote = await a.wait_for(dial(index, test), 12)
        tasks = [a.create_task(pump(r, remote, samples[index] if test else None)), a.create_task(pump(reader, w))]
        await a.wait(tasks, return_when=a.FIRST_COMPLETED)
    except (OSError, EOFError, TimeoutError):
        print(('Aparat','YouTube')[index], 'connection unavailable', flush=True)
    finally:
        w.close()
        if remote:
            remote.close()
        for task in tasks:
            task.cancel()
        await a.gather(*tasks, return_exceptions=True)


async def main(folder, test, outage=False):
    samples=[bytearray(),bytearray()]
    if test:
        data = dict(app='a'*48, aparat='testA?sample=1', youtube='testY')
        for name in ('aparat','youtube'):
            (folder/name).mkdir()
    else:
        data = json.loads(sys.stdin.buffer.readline(4096))
    conf = folder/'nginx.conf'
    conf.write_text(config(data,test).replace('/TEST/',str(folder)+'/'))
    async with await a.start_server(lambda r,w:bridge(r,w,0,test,samples),'127.0.0.1',19441), \
               await a.start_server(lambda r,w:bridge(r,w,1,test,samples),'127.0.0.1',19442) as second:
        if outage:
            second.close()
        proc = await a.create_subprocess_exec('/usr/sbin/nginx','-e','/dev/null','-p',str(folder)+'/',
                                              '-c',str(conf), stdin=a.subprocess.DEVNULL,
                                              stderr=None if test else a.subprocess.DEVNULL)
        try:
            for _ in range(50):
                await a.sleep(.1)
                if proc.returncode is not None:
                    raise RuntimeError('Isolated nginx failed')
                if (folder/'nginx.pid').exists():
                    break
            else:
                raise TimeoutError()
            conf.unlink()
            print('ready',flush=True)
            stop = a.Event()
            a.get_running_loop().add_reader(0,stop.set)
            jobs = [a.create_task(stop.wait()),a.create_task(proc.wait())]
            await a.wait(jobs,return_when=a.FIRST_COMPLETED,timeout=90 if test else 43200)
        finally:
            if proc.returncode is None:
                proc.terminate()
                await proc.wait()
    if test:
        import hashlib
        for i,name in enumerate(('aparat','youtube')):
            files = list((folder/name).glob('*.flv'))
            if outage and i==1:
                assert not files
                print('YouTube sink unavailable as intended')
                continue
            assert data[name].encode() in samples[i], 'Test publish path mismatch'
            assert len(files)==1 and files[0].stat().st_size>10000, name
            print(name,files[0].name,files[0].stat().st_size,hashlib.sha256(files[0].read_bytes()).hexdigest())


if __name__ == '__main__':
    if sys.argv[1:] not in (['--test'],['--outage'],['--arm']):
        raise SystemExit('Explicit mode required')
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        a.run(main(Path(tmp), sys.argv[1]!='--arm',sys.argv[1]=='--outage'))
