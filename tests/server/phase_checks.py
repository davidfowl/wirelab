"""Local absolute phase deadlines. Keep peer writes open until server EOF."""
import hashlib
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tests.direct_checks import DIRECT, POST, NEXT, server

def phase(port, count, body):
    addr=('127.0.0.1',port)
    with ExitStack() as stack:
        peers=[]
        start=time.monotonic()
        for i in range(count):
            s=stack.enter_context(socket.create_connection(addr,timeout=36))
            if body:
                head=(b'Content-Length: 3\r\n' if i%2==0 else b'Transfer-Encoding: chunked\r\n')
                s.sendall(POST+head+b'Expect: 100-continue\r\n\r\n')
                with s.makefile('rb') as r:
                    assert r.readline().startswith(b'HTTP/1.1 100 ') and r.readline()==b'\r\n'
                s.sendall(b'a' if i%2==0 else b'1\r\na\r\n0\r\nX-Trace: a')
            else:
                s.sendall(b'GET /health HTTP/1.1\r\nHost: lo' if i%2==0 else b'GET /heal')
            peers.append(s)
        limit=30 if body else 10
        time.sleep(limit/2)
        for i,s in enumerate(peers):
            s.sendall(b'b' if body else (b'cal' if i%2==0 else b'th HTTP/1.1\r\nHost: partial'))
        for s in peers:
            value=s.recv(64)
            assert not value,(port,body,value)
            elapsed=time.monotonic()-start
            assert limit-.5<=elapsed<limit+4,(port,body,elapsed)
        with socket.create_connection(addr,timeout=4) as fresh, fresh.makefile('rb') as r:
            fresh.sendall(NEXT)
            assert r.readline().startswith(b'HTTP/1.1 200 ') and r.read().endswith(b'\r\n\r\nok\n')
        print(port,'body and trailers' if body else 'start line and fields',count,'workers',round(elapsed,2),'seconds, served next connection',flush=True)

def persistent(port):
    addr=('127.0.0.1',port)
    with socket.create_connection(addr,timeout=16) as s, s.makefile('rb') as r:
        s.sendall(b'GET /health HTTP/1.1\r\nHost: local.test\r\n\r\n')
        assert r.readline().startswith(b'HTTP/1.1 200 ')
        from http.client import parse_headers
        assert parse_headers(r)['Content-Length']=='3' and r.read(3)==b'ok\n'
        start=time.monotonic()
        s.sendall(b'GET /health HTTP/1.1\r\nHost: lo')
        time.sleep(5)
        s.sendall(b'cal')
        assert r.read(1)==b''
        elapsed=time.monotonic()-start
        assert 9.5<=elapsed<14,(port,elapsed)
    print(port,'second request after complete 200, no renewed deadline',round(elapsed,2),'seconds',flush=True)

def run(target):
    cmd,port=target
    binary=cmd[1] if cmd[0]=='dotnet' else cmd[0]
    print(port,binary,hashlib.sha256(Path(binary).read_bytes()).hexdigest(),flush=True)
    with server(cmd,port):
        persistent(port)
        for body in (False,True):
            phase(port,8 if port==18092 else 4,body)

if __name__=='__main__':
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run,DIRECT))
