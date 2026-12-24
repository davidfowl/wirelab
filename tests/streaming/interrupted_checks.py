"""The 100 grants transmission. Only the complete body permits the echo."""
import socket
from http.client import parse_headers
from tests.direct_checks import DIRECT,server
from tests.client.upload_checks import FIRST

def check(port,with_trailers):
    head=(b'POST /echo HTTP/1.1\r\nHost: localhost\r\nExpect: 100-continue\r\n'
          b'Transfer-Encoding: chunked\r\nConnection: close\r\n')
    if with_trailers: head+=b'Trailer: X-Trace\r\n'
    wire=b'6\r\n'+FIRST+b'\r\n0\r\n'
    if with_trailers: wire+=b'X-Trace: client\r\nX-Trace: done\r\n'
    wire+=b'\r\n'
    for k in range(len(wire)+1):
        with socket.create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
            s.sendall(head+b'\r\n')
            assert r.readline()==b'HTTP/1.1 100 Continue\r\n' and r.readline()==b'\r\n'
            s.sendall(wire[:k])
            s.shutdown(socket.SHUT_WR)
            status=r.readline(1024)
            complete=k==len(wire)
            expected=b'200 ' if complete else b'400 '
            assert status.startswith(b'HTTP/1.1 '+expected),(port,k,status)
            headers=parse_headers(r)
            assert 'Transfer-Encoding' not in headers and headers['Connection'].lower()=='close'
            assert headers.get_all('Content-Length')==(['6'] if complete else ['0'])
            assert r.read(7)==(FIRST if complete else b'')
    print(port,len(wire),'proper cuts refused after 100 and one complete echo, trailers',with_trailers)


def pipeline(port):
    from tests.direct_checks import NEXT
    from select import select
    head=(b'POST /echo HTTP/1.1\r\nHost: localhost\r\nExpect: 100-continue\r\n'
          b'Transfer-Encoding: chunked\r\nTrailer: X-Trace\r\n\r\n')
    body=b'2\r\n'+FIRST[:2]+b'\r\n4\r\n'+FIRST[2:]+b'\r\n0\r\nX-Trace:a\r\nX-Trace:b\r\n\r\n'
    stream=body+NEXT
    for k in range(len(stream)+1):
        with socket.create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
            s.sendall(head)
            assert r.readline()==b'HTTP/1.1 100 Continue\r\n' and r.readline()==b'\r\n'
            s.sendall(stream[:k])
            if k<len(body):
                assert not select([s],[],[],.01)[0],(port,k,'premature reply')
            s.sendall(stream[k:])
            for expected in (FIRST,b'ok\n'):
                status=r.readline(1024)
                assert status.startswith(b'HTTP/1.1 200 '),(port,k,status)
                headers=parse_headers(r)
                assert 'Transfer-Encoding' not in headers
                assert headers.get_all('Content-Length')==[str(len(expected))]
                assert r.read(len(expected))==expected,(port,k)
            assert r.read(1)==b''
    print(port,len(stream)+1,'two-write splits after 100 preserved next request')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port):
            for trace in (False,True): check(port,trace)
            pipeline(port)
