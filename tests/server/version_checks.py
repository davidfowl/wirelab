"""Independent version and status expectations on the three direct loopback paths."""
from http.client import parse_headers
from socket import create_connection, create_server
from tests.direct_checks import DIRECT, NEXT, server
from tests.client.responses import ADDR, DIRECT_CLIENTS, request
from tests.client.client_pipeline import process, peer, result
from tests.framing.line_checks import response_bad, request_bad
from tests.server.invitation_checks import response

MALFORMED = [b'http/1.1',b'HTTP/01.1',b'HTTP/1.11',b'HTTP/1.a',b'HTTP/1,1',b'HTTP/1',b'HTTP/+.2']
WHY = b'HTTP/1.1 required\n'

def check_request(port,v,code,method=b'GET'):
    with create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
        wire=method+b' /health '+v+b'\r\nHost: local.test\r\n'
        # HTTP/1.0 gets one reply and a close. The successor must go unanswered.
        legacy=v==b'HTTP/1.0'
        s.sendall(wire+(b'\r\n'+NEXT if code==200 else b'Connection: close\r\n\r\n'))
        for i in range(2 if code==200 and not legacy else 1):
            start=r.readline()
            assert start.startswith(f'HTTP/1.1 {code} '.encode()),(port,v,start)
            headers=parse_headers(r)
            if i or code!=200 or legacy: assert headers['Connection'].lower()=='close'
            n=int(headers['Content-Length'])
            if code==505:
                assert n==len(WHY) and headers['Content-Type']=='text/plain'
            body=r.read(n) if method!=b'HEAD' else b''
            assert body==(WHY if code==505 and method!=b'HEAD' else b'ok\n' if code==200 else b''),(port,v,body)
        assert r.read()==b''

def check_policy(port):
    for minor in range(1,10):
        start=f'POST /echo HTTP/1.{minor}\r\n'.encode()
        fields=b'Expect: 100-continue\r\nContent-Length: 1\r\n\r\n'
        request_bad(port,start+fields)
        with create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
            s.sendall(start+b'Host: local.test\r\n'+fields)
            response(r,100)
            s.sendall(b'z'+NEXT)
            assert response(r,200)['Content-Length']=='1' and r.read(1)==b'z'
            assert response(r,200)['Content-Length']=='3' and r.read()==b'ok\n'

def status(n):
    return f'HTTP/1.{n%9+1} {n} '.encode()+(b'\t\xff' if n%2 else b'')+b'\r\n'

def check_client(listener,cmd):
    for base in range(200,600,16):
        with process(cmd,['GET']*16) as p,peer(listener) as (s,r):
            for i in range(1,17): request(r,'GET',i)
            wire=want=b''
            for n in range(base,base+16):
                if n<300 and n!=201: wire+=status(n-100)+b'\r\n'
                wire+=status(n)+(b'' if n in (204,304) else b'Content-Length: 0\r\n')+b'\r\n'
                want+=f'{n} 0\n'.encode()
            s.sendall(wire)
            result(p,want)
    bad=[v+b' 200 ' for v in MALFORMED+[b'HTTP/0.9',b'HTTP/2.0']]
    bad+=[b'HTTP/1.1 '+x for x in (b'000 ',b'099 ',b'600 ',b'999 ',b'20 ',b'2000 ',b'200',b'2a0 ',b'+20 ',b'200\t')]
    for line in bad: response_bad(listener,cmd,line+b'\r\nContent-Length: 0\r\n\r\n')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port):
            for a in range(10):
                for b in range(10):
                    check_request(port,f'HTTP/{a}.{b}'.encode(),505 if a!=1 else 200)
            check_policy(port)
            for v in MALFORMED: check_request(port,v,400)
            check_request(port,b'HTTP/2.0',505,b'HEAD')
        print(cmd,'100 versions, malformed versions, HEAD suppression, Host before 100, persistent successor')
    with create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in DIRECT_CLIENTS:
            check_client(listener,cmd)
            print(cmd,'99 interim, 400 final, 19 invalid or unsupported response lines')
