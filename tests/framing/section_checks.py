"""Test local wire budgets on complete sections, including the final blank line."""
import errno
import socket
from http.client import parse_headers
from tests.direct_checks import DIRECT, POST, NEXT, TE, server
from tests.client.client_pipeline import EMPTY, peer, process, result
from tests.client.responses import ADDR, DIRECT_CLIENTS, OK, request

def section(prefix, size):
    n=size-len(prefix)-2
    out=bytearray(prefix)
    while n:
        width=min(n,8000)
        assert width>=4
        out.extend(b'X:'+b'a'*(width-4)+b'\r\n')
        n-=width
    out.extend(b'\r\n')
    assert len(out)==size
    return bytes(out)

def cases(prefix):
    for k in (15,16,17):
        options=b"Connection: "+b","*8+b"x\r\nConnection: "+b","*(k-8)+b"keep-alive\r\n\r\n"
        yield f"empty options {k}",prefix+options,k<=16
    yield "invalid option",prefix+b"Connection: a@b\r\n\r\n",False
    for d in (-1,0,1):
        ok=d<=0
        if prefix==POST:
            front,back=b'POST /echo?',b' HTTP/1.1'
        else:
            front,back=b'HTTP/1.1 200 ',b''
        start=front+b'a'*(8192+d-len(front)-len(back))+back
        yield 'start width',start+b'\r\n'+prefix.split(b'\r\n',1)[1]+b'\r\n',ok
        field=b'X:'+b'a'*(8190+d)+b'\r\n\r\n'
        yield 'field width',prefix+field,ok
        yield 'head size',section(prefix,65536+d),ok
        yield 'head count',prefix+b'X:\r\n'*(100+d-prefix.count(b'\r\n')+1)+b'\r\n',ok
        last=prefix+TE+b'0\r\n'
        yield 'trailer width',last+field,ok
        yield 'trailer size',last+section(b'',65536+d),ok
        yield 'trailer count',last+b'X:\r\n'*(100+d)+b'\r\n',ok
    yield 'fold',prefix+b'X: a\r\n b\r\n\r\n',False
    yield 'trailer fold',prefix+TE+b'0\r\nX: a\r\n b\r\n\r\n',False
    yield 'bare CR',prefix+b'X: a\rb\r\n\r\n',False
    yield 'bare LF',prefix+b'X: a\n\r\n',False
    yield 'size LF',prefix+TE+b'0\n\r\n',False
    yield 'data LF',prefix+TE+b'1\r\nz\n0\r\n\r\n',False

def check(port):
    for n,(case,wire,ok) in enumerate(cases(POST),1):
        with socket.create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
            s.sendall(wire+NEXT)
            line=r.readline()
            head=parse_headers(r)
            if ok:
                assert line.startswith(b'HTTP/1.1 200 '),(port,case,line)
                assert head['Content-Length']=='0'
                assert r.readline().startswith(b'HTTP/1.1 200 ')
                assert parse_headers(r)['Content-Length']=='3' and r.read(3)==b'ok\n'
            else:
                # A section past its size or count limit gets 431 (#109).
                # A request line too long for its target gets 414 (#133). One
                # field line past the limit, and anything malformed, gets 400.
                want={'head size':431,'head count':431,'trailer size':431,'trailer count':431,'start width':414}.get(case,400)
                assert line.startswith(b'HTTP/1.1 %d '%want),(port,case,line)
                assert head['Connection'].lower()=='close' and head['Content-Length']=='0'
            try:
                assert r.read(1)==b''
            except ConnectionResetError:
                assert not ok
    print(port,n,'section and delimiter cases with pipeline isolation')

def clients(listener,cmd):
    # Unframed 200 responses would be EOF-delimited. Use a bodyless
    # response for plain fields, preserving the same start-line length
    # in the size calculation.
    for n,(case,wire,ok) in enumerate(cases(OK),1):
        method='GET' if TE in wire else 'HEAD'
        with process(cmd,[method,'GET']) as p,peer(listener) as (s,r):
            request(r,method,1)
            request(r,'GET',2)
            s.sendall(wire+EMPTY)
            try:
                s.shutdown(socket.SHUT_WR)
            except OSError as e:
                # A fast receiver may already have closed. Still require the exact output and exit status.
                if e.errno != errno.ENOTCONN: raise
            result(p,b'200 0\n204 0\n' if ok else b'',0 if ok else 1)
    print(cmd,n,'section and delimiter cases with staged reply isolation')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): check(port)
    with socket.create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in DIRECT_CLIENTS: clients(listener,cmd)
