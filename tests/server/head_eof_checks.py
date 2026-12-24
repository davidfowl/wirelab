"""Every byte cut of a valid request head on fresh and persistent loopback sockets."""
import hashlib,socket,sys
from pathlib import Path
from http.client import parse_headers
from tests.direct_checks import DIRECT,server

HEAD=b'GET /health HTTP/1.1\r\nHost: local.test\r\nX-A: v\r\n\r\n'

def reply(r,code):
    line=r.readline(1024)
    assert line.startswith(b'HTTP/1.1 %d '%code),(code,line)
    h=parse_headers(r)
    assert 'Transfer-Encoding' not in h
    if code==400:
        assert h.get_all('Content-Length')==['0'] and h['Connection'].lower()=='close'
    else:
        assert h.get_all('Content-Length')==['3'] and r.read(3)==b'ok\n'

def check(port):
    for prior in (False,True):
        for cut in range(len(HEAD)+1):
            with socket.create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
                s.sendall((HEAD if prior else b'')+HEAD[:cut])
                s.shutdown(socket.SHUT_WR)
                try:
                    if prior: reply(r,200)
                    if cut: reply(r,200 if cut==len(HEAD) else 400)
                    assert r.read(1)==b''
                except (AssertionError,OSError) as e:
                    raise AssertionError((port,prior,cut,e)) from e
    print(port,2*(len(HEAD)+1),'fresh and pipelined cuts, idle silence, partial 400, complete 200')

if __name__=='__main__':
    for cmd,port in DIRECT:
        if port==18094 and len(sys.argv)>1: cmd=['dotnet',sys.argv[1],'serve']
        binary=Path(cmd[1] if port==18094 else cmd[0])
        print(binary.name,hashlib.sha256(binary.read_bytes()).hexdigest())
        with server(cmd,port): check(port)
