"""Loopback wire tests for closed interval retrieval. No HTTP client library."""
import fcntl
from pathlib import Path
from contextlib import contextmanager
import socket
from select import select
import subprocess
from tests.client.responses import DIRECT_CLIENTS
from tests.direct_checks import DIRECT,server

def matrix():
    for cmd,port in DIRECT:
        with server(cmd,port):
            for client in DIRECT_CLIENTS:
                for first,last,expected in [('01','01',b'206 1 1-1\nk'),('1','99',b'206 2 1-2\nk\n'),('3','9',b'416 0\n')]:
                    p=subprocess.run(client+['range',str(port),first,last],capture_output=True,timeout=10)
                    assert (p.returncode,p.stdout)==(0,expected),(client,port,p)
        print(port,'all three clients verified one byte, clipped end and no overlap')

def fixture(listener,client,wire,expected,gate=None):
    with subprocess.Popen(client+['range','18095','001','009'],stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        try:
            with listener.accept()[0] as sock:
                sock.settimeout(8)
                request=b''
                while b'\r\n\r\n' not in request:
                    block=sock.recv(1024)
                    assert block and len(request)<1024
                    request+=block
                assert request==b'GET /health HTTP/1.1\r\nHost: localhost:18095\r\nRange: bytes=1-9\r\nConnection: close\r\n\r\n',request
                if gate is not None:
                    sock.sendall(wire[:gate])
                    # No header, bytes, or premature process close while framing is pending.
                    assert not select([p.stdout],[],[],0.075)[0],(client,gate)
                    wire=wire[gate:]
                try:
                    for i in range(0,len(wire),7): sock.sendall(wire[i:i+7])
                except (BrokenPipeError,ConnectionResetError):
                    assert expected is None
            data,errors=p.communicate(timeout=10)
            ok=(p.returncode==0 and data==expected) if expected is not None else (p.returncode==1 and not data)
            assert ok,(client,wire[:180],p.returncode,data,errors)
        finally:
            if p.poll() is None: p.kill()

def cases():
    start=b'HTTP/1.1 206 Partial Content\r\n'
    key=b'Content-Range: '
    length=b'Content-Length: 2\r\n\r\nxy'
    fields=key+b'bytes 1-2/3\r\n'
    for v in [b'bytes 1-2/3',b'Bytes 01-002/*',b'bytes 1-2/'+b'9'*300,b'bytes 8-9/10']:
        yield start+key+v+b'\r\n'+length,(b'206 2 8-9\nxy' if v.startswith(b'bytes 8') else b'206 2 1-2\nxy')
    yield b'HTTP/1.1 103 Early Hints\r\nContent-Range: invalid\r\n\r\n'+start+fields+length,b'206 2 1-2\nxy'
    yield start+fields+b'Transfer-Encoding: chunked\r\n\r\n1\r\nx\r\n1\r\ny\r\n0\r\n\r\n',b'206 2 1-2\nxy'
    yield start+fields+b'\r\nxy',b'206 2 1-2\nxy'
    yield b'HTTP/1.1 200 OK\r\nContent-Range: ignored\r\n'+length,b'200 2\nxy'
    bad=b'HTTP/1.1 416 Range Not Satisfiable\r\n'
    yield bad+length,b'416 2\nxy'
    yield bad+key+b'bytes */0\r\n'+length,b'416 2\nxy'
    yield bad+fields+length,None
    yield bad+key+b'bytes */*\r\n'+length,None
    yield start+b'Content-Type: Multipart/ByteRanges ; boundary=test\r\n'+fields+length,None
    yield start+length,None
    yield start+fields+fields+length,None
    yield start+fields+length[:-1],None
    yield start+fields+b'Transfer-Encoding: chunked\r\n\r\n1\r\nx\r\n0\r\n\r\n',None
    for v in [b'bytes 0-1/3',b'bytes 9-10/11',b'bytes 2-1/3',b'bytes 1-2/2',b'bytes 1-2/0',
              b'bytes 1-1/3',b'bytes 1-3/4',b'bytes */3',b'bytes 1-2/',b'bytes 1-2/3/4',
              b'bytes 1-2/+3',b'bytes 1-2/3, bytes 1-2/3',b'items 1-2/3',b'bytes 1-2 /3',
              b'bytes 1-'+b'9'*300+b'/*',b'bytes 1-2/'+b'9'*300+b'x']:
        yield start+key+v+b'\r\n'+length,None

def check_publication(listener,client):
    head=(b'HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 1-2/3\r\n'
          b'Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n')
    body=b'2;ext="test"\r\nxy\r\n0\r\nX-End: ok\r\n\r\n'
    wire=head+body
    # The payload already has the right length at the first gate.
    for offset in [body.index(b'xy')+2,body.index(b'X-End'),len(body)-1]:
        fixture(listener,client,wire,b'206 2 1-2\nxy',len(head)+offset)
    for offset in range(len(body)):
        fixture(listener,client,head+body[:offset],None)
    for invalid in [b'Content-Length: 2\r\n',b'Bad Name: v\r\n',b' X: v\r\n']:
        fixture(listener,client,wire[:-2]+invalid+b'\r\n',None)
    no_span=head.replace(b'Content-Range: bytes 1-2/3\r\n',b'')
    fixture(listener,client,no_span+body[:-2]+b'Content-Range: bytes 1-2/3\r\n\r\n',None)
    print(client,'withheld at 3 gates and rejected',len(body),'truncated bodies, 3 invalid trailers and a trailer-only range')

@contextmanager
def origin():
    lock=Path(__file__).resolve().parents[3]/'scratch/http11-18095.lock'
    with lock.open('a') as owner, socket.socket() as listener:
        fcntl.flock(owner,fcntl.LOCK_EX)
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        listener.bind(('127.0.0.1',18095))
        listener.listen()
        listener.settimeout(12)
        yield listener

def partial_reply(last,total):
    return (f'HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 1-{last}/{total}\r\n'
            'Transfer-Encoding: chunked\r\n\r\n1\r\nx\r\n1\r\ny\r\n0\r\nX-End: ok\r\n\r\n').encode()

if __name__=='__main__':
    matrix()
    with origin() as listener:
        for client in DIRECT_CLIENTS:
            check_publication(listener,client)
            tests=list(cases())
            for wire,expected in tests: fixture(listener,client,wire,expected)
            print(client,len(tests),'range replies checked, refused',sum(e is None for _,e in tests),'without publishing any bytes')
