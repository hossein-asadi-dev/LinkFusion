"""Transfer through the proxy to the optional loopback-only benchmark on the relay."""
import os
import socket
import time


def transfer(kind, size, port=18766, cancel=None):
    with socket.create_connection(('127.0.0.1',port),5) as conn:
        conn.settimeout(15)
        conn.sendall(b'CONNECT 127.0.0.1:19841 HTTP/1.1\r\nHost: 127.0.0.1:19841\r\n\r\n')
        with conn.makefile('rb') as f:
            status=f.readline()
            if b' 200 ' not in status:
                raise RuntimeError(status)
            while f.readline() not in (b'\r\n',b''):
                pass
            payload=os.urandom(size) if kind==b'U' else b''
            start=time.perf_counter()
            conn.sendall(kind+size.to_bytes(4,'big')+payload)
            if kind==b'U':
                if f.read(2)!=b'OK':raise RuntimeError('no acknowledgement')
            else:
                remaining = size
                while remaining:
                    if cancel and cancel.is_set():
                        return None
                    chunk = f.read(min(remaining, 32768))
                    if not chunk:
                        raise RuntimeError('incomplete download')
                    remaining -= len(chunk)
            return size*8e-6/(time.perf_counter()-start)
