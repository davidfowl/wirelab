"""Check reuse after an unused request body on the local missing-route fixture."""
from http.client import parse_headers
from socket import create_connection, SHUT_WR
from tests.direct_checks import DIRECT, NEXT, TE, server

START=b'POST /unused HTTP/1.1\r\nHost: local.test\r\n'
FIXED=b'Content-Length: 3\r\n\r\nabc'
CHUNKS=TE+b'3;x=y\r\nabc\r\n0\r\nX-Test: ok\r\n\r\n'

def check(port):
    for body in [FIXED, CHUNKS]:
        with create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
            s.sendall(START+body+NEXT)
            assert r.readline().startswith(b'HTTP/1.1 404 ')
            assert parse_headers(r)['Content-Length']=='0'
            assert r.readline().startswith(b'HTTP/1.1 200 ')
            assert parse_headers(r)['Content-Length']=='3' and r.read()==b'ok\n'
    for body in [TE+b'3\r\nabcX',TE+b'3\r\nabc\r\n0\r\nBad trailer\r\n\r\n']:
        with create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
            s.sendall(START+body+NEXT)
            assert r.readline().startswith(b'HTTP/1.1 400 ')
            h=parse_headers(r)
            assert h['Connection']=='close' and h['Content-Length']=='0' and r.read()==b''
    count=0
    for body in [FIXED, CHUNKS]:
        for cut in range(body.index(b'\r\n\r\n')+4,len(body)):
            with create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
                s.sendall(START+body[:cut])
                s.shutdown(SHUT_WR)
                line=r.readline()
                assert line.startswith(b'HTTP/1.1 400 '),(port,cut,line)
                h=parse_headers(r)
                assert h['Connection']=='close' and h['Content-Length']=='0' and r.read()==b''
                count+=1
    print(port,'two successful drains, two malformed drains with no successor, premature EOF returned 400 and closed',count,'times')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): check(port)
