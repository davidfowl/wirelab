"""Only a reply to an outstanding request may retire that request."""
from contextlib import contextmanager
import socket
import select
import subprocess
from tests.client.responses import ADDR, DIRECT_CLIENTS, OK, CHUNKS, BINARY, request

HINT=b"HTTP/1.1 103 Early Hints\r\nLink: </asset>\r\n\r\n"
EMPTY=b"HTTP/1.1 204 No Content\r\n\r\n"
HUGE=b"Content-Length: "+b"9"*100+b"\r\n\r\n"
CLOSE=OK+b"Content-Length: 1\r\nConnection: close\r\n\r\nz"
METHODS=["HEAD","GET","GET","GET","HEAD","GET"]
WIRES=[HINT*2+OK+HUGE,CHUNKS,b"HTTP/1.1 304 Not Modified\r\n"+HUGE,
       EMPTY,OK+b"Transfer-Encoding: chunked\r\n\r\n",HINT+CLOSE]
EXPECTED=b"200 0\n200 5\n"+BINARY+b"304 0\n204 0\n200 0\n200 1\nz"

@contextmanager
def process(cmd, methods, *, fields=False, sections=False):
    mode = "pipeline-sections" if sections else "pipeline-fields" if fields else "pipeline"
    with subprocess.Popen(cmd+[mode]+methods,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        try:
            yield p
        finally:
            if p.poll() is None: p.kill()

@contextmanager
def peer(listener):
    with listener.accept()[0] as sock, sock.makefile("rb",buffering=0) as reader:
        sock.settimeout(5)
        sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        yield sock,reader

def result(p,want,code=0):
    out,err=p.communicate(timeout=6)
    assert p.returncode==code and out==want,(p.args,p.returncode,out,err)

def batch(listener,cmd,step):
    with process(cmd,METHODS) as p, peer(listener) as (s,r):
        # Never respond until all six request heads arrive.
        for i,m in enumerate(METHODS,1): request(r,m,i)
        wire=b"".join(WIRES)
        for i in range(0,len(wire),step): s.sendall(wire[i:i+step])
        result(p,EXPECTED)

def field_results(listener,cmd):
    # A 103 and trailers are separate from the final initial fields.
    # Keep repeated lines in order, including a quoted comma and a colon.
    fields = (b'LiNk: </a>; rel=first; title="a,b"\r\nX-Pad:\t red:blue \t\r\n'
              b'LINK:</b>; rel=last\r\nX-Blank: \t\r\nX-Inside: a\tb\r\nTransfer-Encoding: chunked\r\n\r\n')
    final = OK + fields + b"1\r\nx\r\n0\r\nX-Tail: ignored\r\n\r\n"
    expected = (b'link:</a>; rel=first; title="a,b"\r\nx-pad:red:blue\r\n'
                b'link:</b>; rel=last\r\nx-blank:\r\nx-inside:a\tb\r\ntransfer-encoding:chunked\r\n\r\n200 1\nx')
    for wire, want, code in ((HINT+final+EMPTY, expected+b"\r\n204 0\n", 0),
                             (HINT+final[:-1], b"", 1)):
        with process(cmd,["GET","GET"],fields=True) as p, peer(listener) as (s,r):
            request(r,"GET",1)
            request(r,"GET",2)
            s.sendall(wire)
            s.shutdown(socket.SHUT_WR)
            result(p,want,code)

def window(listener,cmd):
    with process(cmd,["GET"]*18) as p, peer(listener) as (s,r):
        for i in range(1,17): request(r,"GET",i)
        assert not select.select([s],[],[],.1)[0]
        s.sendall(EMPTY*16)
        for i in range(17,19): request(r,"GET",i)
        s.sendall(EMPTY*2)
        result(p,b"204 0\n"*18)

def close_retry(listener,cmd):
    with process(cmd,["GET","HEAD","GET"]) as p:
        with peer(listener) as (s,r):
            for i,m in enumerate(["GET","HEAD","GET"],1): request(r,m,i)
            # Extra bytes must not satisfy a request after the close signal.
            s.sendall(CLOSE+EMPTY)
        with peer(listener) as (s,r):
            request(r,"HEAD",2)
            assert not select.select([s],[],[],.1)[0]
            s.sendall(OK+HUGE)
            request(r,"GET",3)
            s.sendall(CHUNKS)
            result(p,b"200 1\nz200 0\n200 5\n"+BINARY)

def truncated(listener,cmd):
    with process(cmd,["GET"]*3) as p, peer(listener) as (s,r):
        for i in range(1,4): request(r,"GET",i)
        s.sendall(EMPTY+HINT+CHUNKS[:-2])
        s.shutdown(socket.SHUT_WR)
        result(p,b"204 0\n",1)

def eof_boundary(listener,cmd):
    with process(cmd,["GET","GET"]) as p:
        with peer(listener) as (s,r):
            request(r,"GET",1)
            request(r,"GET",2)
            s.sendall(OK+b"\r\n"+EMPTY)
            s.shutdown(socket.SHUT_WR)
        with peer(listener) as (s,r):
            request(r,"GET",2)
            s.sendall(EMPTY)
            result(p,b"200 %d\n"%len(EMPTY)+EMPTY+b"204 0\n")

if __name__=="__main__":
    with socket.create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in DIRECT_CLIENTS:
            for step in [8192,7,1]: batch(listener,cmd,step)
            field_results(listener,cmd)
            window(listener,cmd)
            close_retry(listener,cmd)
            truncated(listener,cmd)
            eof_boundary(listener,cmd)
            print(cmd,"passed ordered final fields, FIFO correlation, 16-request window, serial recovery, truncated trailers and EOF")
