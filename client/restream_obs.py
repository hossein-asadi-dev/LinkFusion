"""Joker-Blue OBS studio relay. No OBS process is launched by this tool."""
import argparse
import asyncio as a
import json
import os
from pathlib import Path
import secrets
import shutil
import sys
import network_tasks

ROOT = Path(os.environ['APPDATA'])/'obs-studio/basic/profiles'
NAME = 'LinkFusion_Multistream'
LOCAL = 'rtmp://127.0.0.1:19357/'


def setup():
    source = ROOT/'LinkFusion_YouTube_Blue'
    target = ROOT/NAME
    target.mkdir(exist_ok=False)
    text = (source/'basic.ini').read_text(encoding='utf-8-sig')
    (target/'basic.ini').write_text(text.replace('Name='+source.name,'Name='+NAME), encoding='utf-8')
    shutil.copyfile(source/'streamEncoder.json',target/'streamEncoder.json')
    service = dict(type='rtmp_custom', settings=dict(server=LOCAL+secrets.token_hex(24),key='feed',use_auth=False))
    (target/'service.json').write_text(json.dumps(service),encoding='utf-8')


def settings():
    def read(name):
        return json.loads((ROOT/name/'service.json').read_text(encoding='utf-8-sig'))['settings']
    local = read(NAME)
    if not local['server'].startswith(LOCAL) or local['key']!='feed':
        raise ValueError('Unexpected multistream profile')
    return dict(app=local['server'][len(LOCAL):],aparat=read('LinkFusion_Aparat')['key'],
                youtube=read('LinkFusion_YouTube_Blue')['key'])


async def close(proc):
    proc.stdin.close()
    try:
        await a.wait_for(proc.wait(),10)
    except TimeoutError:
        proc.kill()
        await proc.wait()


async def pump(r,w):
    while data:=await r.read(65536):
        w.write(data)
        await w.drain()


async def main(mode,links):
    test=mode!='arm'
    devices={name:ip for ip,(_,name) in network_tasks.interfaces().items()}
    ips=[devices[n] for n in links]
    if not ips or len(set(ips))!=len(ips):
        raise ValueError('Select distinct adapters')
    data=None if test else settings()
    command='runuser -u linkfusion -- python3 -Bu /opt/lf-stream/restream.py'
    opts=dict(stdin=-1,stdout=-1)
    ssh=await a.create_subprocess_exec('ssh','-T','-oBatchMode=yes','-oClearAllForwardings=yes',
        '-oServerAliveInterval=10','-oServerAliveCountMax=3','joker-root',command+' --'+mode,**opts)
    try:
        if data:
            ssh.stdin.write(json.dumps(data).encode()+b'\n')
            await ssh.stdin.drain()
        if (await a.wait_for(ssh.stdout.readline(),20)).strip()!=b'ready':
            raise RuntimeError('Joker relay unavailable')
        client=await a.create_subprocess_exec(sys.executable,'-Bu',str(Path(__file__).with_name('udp.py')),
             '--control',*ips,env=dict(os.environ,LINKFUSION_RELAY='joker-blue',LINKFUSION_PROXY_PORT='18779',
             LINKFUSION_SESSION_BENCH='0'),**opts)
        try:
            if (await a.wait_for(client.stdout.readline(),50)).strip()!=b'ready':
                raise RuntimeError('Joker-Blue unavailable')
            client.stdin.write(b'Y')
            async def drain():
                while await client.stdout.readline():
                    pass
            monitor=a.create_task(drain())
            active=False
            done=a.Event()
            async def accept(r,w):
                nonlocal active
                if active:
                    w.close()
                    return
                active=True
                remote=None
                tasks=[]
                try:
                    rr,remote=await a.open_connection('127.0.0.1',18779)
                    remote.write(b'CONNECT stream.linkfusion.invalid:443 HTTP/1.1\r\nHost: stream.linkfusion.invalid\r\n\r\n')
                    if not (await a.wait_for(rr.readuntil(b'\r\n\r\n'),20)).startswith(b'HTTP/1.1 200 '):
                        raise ConnectionError('Joker input unavailable')
                    tasks=[a.create_task(pump(r,remote)),a.create_task(pump(rr,w))]
                    await a.wait(tasks,return_when=a.FIRST_COMPLETED)
                finally:
                    w.close()
                    if remote:remote.close()
                    for task in tasks:task.cancel()
                    await a.gather(*tasks,return_exceptions=True)
                    done.set()
            async with await a.start_server(accept,'127.0.0.1',19357):
                print('Test sinks only' if test else 'Ready for manual OBS start',flush=True)
                if test:
                    ff=next(Path('.venv/stream-test').rglob('ffmpeg*.exe'))
                    proc=await a.create_subprocess_exec(str(ff),'-loglevel','error','-re','-f','lavfi','-i',
                        'testsrc2=size=480x270:rate=25','-f','lavfi','-i','sine=frequency=440','-t','10',
                        '-c:v','libx264','-preset','veryfast','-g','25','-b:v','600k','-c:a','aac',
                        '-f','flv',LOCAL+'a'*48+'/feed')
                    try:
                        if await a.wait_for(proc.wait(),40):raise RuntimeError('Test publisher failed')
                    finally:
                        if proc.returncode is None:proc.kill()
                    await a.sleep(3)
                else:
                    await a.wait([monitor,a.create_task(ssh.wait()),a.create_task(done.wait())],
                                 return_when=a.FIRST_COMPLETED)
        finally:
            await close(client)
    finally:
        await close(ssh)
    if test:
        print((await ssh.stdout.read()).decode())
        if ssh.returncode:raise RuntimeError('Receiver check failed')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['setup','test','outage','arm'])
    parser.add_argument('adapters',nargs='*')
    args=parser.parse_args()
    if args.mode=='setup':
        setup()
    else:
        a.run(main(args.mode,args.adapters or ['Wi-Fi 3','Ethernet 3']))
