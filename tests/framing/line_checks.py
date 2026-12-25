"""Small, synthetic delimiter checks against our own loopback endpoints."""
from socket import create_connection,create_server,SHUT_WR
from select import select
from http.client import parse_headers
from tests.direct_checks import POST, TE, NEXT, DIRECT, server
from tests.client.client_pipeline import process,peer,result
from tests.client.responses import ADDR, DIRECT_CLIENTS, OK, request

# Keep a payload containing CRLF in the positive case. No chunk extension:
# a server refuses those (spec/FRAMING.md). extension_checks covers the clients.
LINES=[b'3',b'a\r\n',b'0',b'X-Test: ok',b'']
END=b'\r\n'
def body(ends):
    return b''.join(x+y for x,y in zip(LINES,ends))

def response_bad(listener,cmd,data):
    with process(cmd,['GET']) as p,peer(listener) as (s,r):
        request(r,'GET',1)
        s.sendall(data)
        s.shutdown(SHUT_WR)
        result(p,b'',1)

def request_bad(port,data):
    with create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
        s.sendall(data)
        status=r.readline()
        assert status.startswith(b'HTTP/1.1 400 '),(port,status,data[-28:])
        headers=parse_headers(r)
        assert headers['Connection']=='close' and headers['Content-Length']=='0' and r.read()==b''

def invalid():
    for i in range(len(LINES)):
        for bad in (b'\n',b'\r\r\n',b'\r!',b'\0\n'):
            ends=[END]*len(LINES)
            ends[i]=bad
            yield body(ends)

def check_server(port):
    prefix=POST+TE
    for data in invalid(): request_bad(port,prefix+data)
    for place in range(4):
        request_bad(port,prefix.replace(END,b'\n',place+1).replace(b'\n',END,place))
    # Check a pending CR independently of the LF-only policy. No response
    # may be committed until the next octet distinguishes CRLF from error.
    for cut in [i+1 for i,c in enumerate(prefix) if c==13]:
        with create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
            s.sendall(prefix[:cut])
            assert not select([s],[],[],.025)[0],(port,cut)
            s.sendall(b'!')
            assert r.readline().startswith(b'HTTP/1.1 400 ')
            h=parse_headers(r)
            assert h['Connection'].lower()=='close' and h['Content-Length']=='0' and r.read()==b''
    print(port,'rejected',prefix.count(b'\r'),'bare CR head splits immediately after the non-LF octet')
    # Once a delimiter is impossible, the server must not wait for more bytes.
    before=prefix+LINES[0]+END+LINES[1]
    for n in range(256):
        if n!=13: request_bad(port,before+bytes([n]))
        if n!=10: request_bad(port,before+b'\r'+bytes([n]))
    wire=prefix+body([END]*5)
    for split in [i+1 for i,c in enumerate(wire) if c==13]:
        with create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
            s.sendall(wire[:split])
            assert not select([s],[],[],.025)[0],(port,split)
            s.sendall(wire[split:]+NEXT)
            for expected in (b'a\r\n',b'ok\n'):
                assert r.readline().startswith(b'HTTP/1.1 200 ')
                assert parse_headers(r)['Content-Length']=='3'
                assert r.read(3)==expected
            assert r.read()==b''
    print(port,'rejected 510 impossible payload delimiter prefixes without EOF, 20 broken chunk lines and four bare head LFs, accepted',wire.count(b'\r'),'CR splits with exact reuse')

def check_client(listener,cmd):
    for data in invalid(): response_bad(listener,cmd,OK+TE+data)
    for pos in range(3):
        response_bad(listener,cmd,(OK+TE).replace(END,b'\n',pos+1).replace(b'\n',END,pos)+body([END]*5))
    with process(cmd,['GET','GET']) as p,peer(listener) as (s,r):
        request(r,'GET',1)
        request(r,'GET',2)
        for part in (OK+TE+body([END]*5)).splitlines(keepends=True):
            s.sendall(part[:-1])
            s.sendall(part[-1:])
        s.sendall(b'HTTP/1.1 204 No Content\r\n\r\n')
        result(p,b'200 3\na\r\n204 0\n')
    print(cmd,'rejected 23 invalid endings and preserved payload CRLF and following 204')

if __name__=='__main__':
    for launch,port in DIRECT:
        with server(launch,port): check_server(port)
    with create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in DIRECT_CLIENTS: check_client(listener,cmd)
