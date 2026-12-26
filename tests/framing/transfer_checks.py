"""Direct loopback tests. Oracle counts coding occurrences without using a transition table."""
from itertools import product
import socket
from http.client import parse_headers
from tests.direct_checks import DIRECT, POST, NEXT, server
from tests.client.client_pipeline import EMPTY, peer, process, result
from tests.client.responses import ADDR, DIRECT_CLIENTS, OK, request

TE=b"Transfer-Encoding: "
EXT=b'custom ; x = "a,b;\\"c" ; other=token'
CHUNK=b'cHuNkEd'

def fields(lines):
    return b''.join(TE+value+b'\r\n' for value in lines)

def sequences():
    for n in range(1,6):
        for tokens in product((EXT,CHUNK),repeat=n):
            # Exactly one final chunk determines a usable boundary. Only
            # bare chunked can actually be decoded by these fixtures.
            boundary=tokens.count(CHUNK)==1 and tokens[-1]==CHUNK
            status=400 if not boundary else 200 if n==1 else 501
            for cuts in product((False,True),repeat=n-1):
                lines=[tokens[0]]
                for cut,token in zip(cuts,tokens[1:]):
                    if cut: lines.append(token)
                    else: lines[-1]+=b' ,\t'+token
                # One Transfer-Encoding line only (spec/FRAMING.md).
                yield fields(lines),status if len(lines)==1 else 400
    for value in [b'',b', ,',b'chunked;x=1',b'x;=x,chunked',b'x;a,chunked',
                  b'x;a=,chunked',b'x;a="unterminated,chunked',b'x;a="a"b,chunked',
                  b'x;a="trailing\\',b'chunked gzip',b','*17+CHUNK]:
        yield fields([value]),400
    # Empty list elements are refused, on one line or two.
    yield fields([b','*8, b','*7+CHUNK]),400
    yield fields([b','+CHUNK]),400
    yield fields([CHUNK+b','],),400
    yield fields([EXT,CHUNK])+b'Content-Length: 0\r\n',400
    yield fields([b'custom;param=""',CHUNK]),400
    yield fields([b'custom;param="", '+CHUNK]),501

def listener(port):
    for count,(headers,status) in enumerate(sequences(),1):
        with socket.create_connection(('127.0.0.1',port),timeout=5) as s, s.makefile('rb') as r:
            s.sendall(POST+headers+b'Expect: 100-continue\r\n\r\n')
            first=r.readline()
            assert first.startswith(b'HTTP/1.1 %d '%(100 if status==200 else status)),(port,headers,status,first)
            response=parse_headers(r)
            if status==200:
                s.sendall(b'1\r\nx\r\n0\r\n\r\n'+NEXT)
                for data in [b'x',b'ok\n']:
                    assert r.readline().startswith(b'HTTP/1.1 200 ')
                    assert parse_headers(r)['Content-Length']==str(len(data))
                    assert r.read(len(data))==data
            else:
                assert response['Connection'].lower()=='close' and response['Content-Length']=='0'
            assert r.read(1)==b''
    print(port,count,'coding chains with Expect, final status, close or exact reuse')

def client(listener,cmd):
    for code,headers in [(200,fields([EXT+b', '+CHUNK])),(304,fields([b'gzip']))]:
        method='HEAD' if code==200 else 'GET'
        with process(cmd,[method,'GET']) as p,peer(listener) as (s,r):
            request(r,method,1)
            request(r,'GET',2)
            s.sendall(b'HTTP/1.1 %d ok\r\n'%code+headers+b'\r\n'+EMPTY)
            result(p,b'%d 0\n204 0\n'%code)
    for method,lines in [('GET',[EXT+b', '+CHUNK]),('GET',[b'gzip']),('GET',[CHUNK,b'gzip']),
                         ('HEAD',[CHUNK,CHUNK]),('HEAD',[b'x;a=,chunked']),('HEAD',[EXT,CHUNK]),('HEAD',[CHUNK+b','])]:
        with process(cmd,['GET',method]) as p,peer(listener) as (s,r):
            request(r,'GET',1)
            request(r,method,2)
            s.sendall(EMPTY+OK+fields(lines)+b'\r\n1\r\nx\r\n0\r\n\r\n')
            s.shutdown(socket.SHUT_WR)
            result(p,b'204 0\n',1)
    print(cmd,'preserved two metadata boundaries and rejected seven invalid or undecodable replies')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): listener(port)
    with socket.create_server(ADDR) as fixture:
        fixture.settimeout(6)
        for cmd in DIRECT_CLIENTS: client(fixture,cmd)
