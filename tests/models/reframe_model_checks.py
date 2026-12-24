"""Bounded store-and-forward fixture. Each side can choose its framing."""
import socket
from io import BytesIO
from http.client import parse_headers
from tests.direct_checks import DIRECT,POST,NEXT
from tests.interop import server
from tests.client.responses import request,ADDR,DIRECT_CLIENTS,OK
from tests.client.client_pipeline import process,peer,result,EMPTY
from tla.histories import framing

def frame(mode,body,step):
    if mode=='fixed':
        return b'Content-Length: %d\r\n\r\n'%len(body)+body
    out=bytearray(b'Transfer-Encoding: chunked\r\n\r\n')
    for i in range(0,len(body),step):
        chunk=body[i:i+step]
        out.extend(b'%x\r\n'%len(chunk)+chunk+b'\r\n')
    return bytes(out)+b'0\r\n\r\n'

def consume(r):
    fields=parse_headers(r)
    if 'Content-Length' in fields:
        assert 'Transfer-Encoding' not in fields
        n=int(fields['Content-Length'])
        data=r.read(n)
        assert len(data)==n
        return data
    assert fields.get_all('Transfer-Encoding')==['chunked']
    data=bytearray()
    while True:
        n=int(r.readline(32),16)
        piece=r.read(n)
        assert len(piece)==n and r.read(2)==b'\r\n'
        if n==0: return bytes(data)
        data.extend(piece)

def transform(source,target,data,suffix):
    r=BytesIO(frame(source,data,1)+suffix)
    decoded=consume(r)
    tail=r.read()
    assert (decoded,tail)==(data,suffix)
    return frame(target,decoded,17)+tail

def cases():
    for src,dst,n in sorted(framing()):
        yield src,dst,bytes(range(1,n+1))
        if n==2: yield src,dst,bytes(range(256))+b'\r\n0\r\n\r\n'

def origin(port):
    for src,dst,data in cases():
        wire=POST+transform(src,dst,data,NEXT)
        for cut in (0,len(wire)-len(NEXT)-1,len(wire)-len(NEXT)+1):
            with socket.create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
                s.sendall(wire[:cut])
                s.sendall(wire[cut:])
                for wanted in (data,b'ok\n'):
                    assert r.readline().startswith(b'HTTP/1.1 200 ')
                    assert consume(r)==wanted,(port,src,dst,len(data))
                assert r.read(1)==b''
    print(port,'48 request schedules preserved bytes and exact successor')

def client(listener,cmd):
    for src,dst,data in cases():
        with process(cmd,['GET','GET']) as p,peer(listener) as (s,r):
            for i in (1,2): request(r,'GET',i)
            s.sendall(OK+transform(src,dst,data,EMPTY))
            result(p,b'200 %d\n'%len(data)+data+b'204 0\n')
    print(cmd,'16 response projections preserved bytes and exact successor')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): origin(port)
    with socket.create_server(ADDR) as listener:
        listener.settimeout(7)
        for cmd in DIRECT_CLIENTS: client(listener,cmd)
