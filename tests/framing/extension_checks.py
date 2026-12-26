"""Independent RFC grammar against direct loopback senders and receivers."""
import re,socket,sys
from http.client import parse_headers
from tests.direct_checks import DIRECT,POST,TE,NEXT,server
from tests.client.client_pipeline import process,peer,result,EMPTY
from tests.client.responses import ADDR,DIRECT_CLIENTS,OK,request

W=rb'[ \t]*'
T=rb"[!#$%&'*+.^_`|~0-9a-zA-Z-]+"
Q=rb'"(?:[\t !\x23-\x5b\x5d-\x7e\x80-\xff]|\\[\t\x20-\x7e\x80-\xff])*"'
GRAMMAR=re.compile(rb'(?:'+W+b';'+W+T+rb'(?:'+W+b'='+W+rb'(?:'+T+b'|'+Q+rb'))?)*')
SAMPLES=[b'',b';a=b;b=c',b'; a=b',b';novalue',b';a;b',b';novalue;a=b',b';a=b;novalue',
         b';a=""',b';a="hello world"',b';a="a\\"b"',b' ;a=b',b'\t; x \t= "\xff;\\\t" ;y',b';a = t ; b',
         b';\rxx',b';\nxx',b'; ',b';;;',b' ;',b';a,',b';a\n',b';a\r',b';hello world',b' ',
         b';x ',b';x=y\t',b';x="" ',b';=x',b';x=',b';x="unfinished',b';x="a\\',b';x="abc\\"',b';x="a"b']
COMPLEX=b' \t; x = "a\\\\" ;more=token;empty="";flag'

def cases():
    yield from SAMPLES
    for n in range(256):
        c=bytes([n])
        yield b';'+c
        yield b';x='+c
        yield b';x="'+c+b'"'
        yield b';x="\\'+c+b'"'

def body(ext,last):
    a,b=(b'',ext) if last else (ext,b'')
    return b'3'+a+b'\r\na\x00b\r\n0'+b+b'\r\nX-Note: done\r\n\r\n'

def check(port,ext,last,ok,cut=None):
    with socket.create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        data=body(ext,last)
        s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        if cut is None: s.sendall(POST+TE+data+NEXT)
        else:
            s.sendall(POST+TE+data[:cut])
            s.sendall(data[cut:]+NEXT)
        if ok:
            for payload in (b'a\0b',b'ok\n'):
                line=r.readline()
                assert line.startswith(b'HTTP/1.1 200 '),(port,ext,last,line)
                assert parse_headers(r).get_all('Content-Length')==['3'] and r.read(3)==payload
        else:
            line=r.readline()
            assert line.startswith(b'HTTP/1.1 400 '),(port,ext,last,line)
            h=parse_headers(r)
            assert h['Connection'].lower()=='close' and h.get_all('Content-Length')==['0']
        try: assert r.read(1)==b''
        except ConnectionResetError: assert not ok

def servers():
    assert GRAMMAR.fullmatch(COMPLEX)
    for cmd,port in DIRECT:
        with server(cmd,port):
            count=[0,0]
            splits=0
            for last in (False,True):
                for ext in cases():
                    # A server refuses every extension, also one the grammar
                    # allows (spec/FRAMING.md). Only our clients read them.
                    ok=ext==b''
                    check(port,ext,last,ok)
                    count[ok]+=1
                for i in range(len(body(b'',last))+1):
                    check(port,b'',last,True,i)
                    splits+=1
            print(port,count[1],'plain size lines retained payload and next response,',count[0],'extensions refused and closed,',splits,'split schedules')

def client(listener,cmd,ext,last,ok):
    """Send one response with this extension and a second one behind it."""
    with process(cmd,['GET','GET']) as p,peer(listener) as (s,r):
        request(r,'GET',1)
        request(r,'GET',2)
        s.sendall(OK+TE+body(ext,last)+EMPTY)
        result(p,b'200 3\na\0b204 0\n' if ok else b'',0 if ok else 1)

def clients():
    with socket.create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in DIRECT_CLIENTS:
            n=0
            for last in (False,True):
                for ext in SAMPLES+[COMPLEX]:
                    client(listener,cmd,ext,last,bool(GRAMMAR.fullmatch(ext)))
                    n+=1
            print(cmd,n,'response extension decisions with staged output and exact following 204')

if __name__=='__main__':
    if '--clients' not in sys.argv: servers()
    if '--servers' not in sys.argv: clients()
