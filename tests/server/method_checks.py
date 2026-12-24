"""Test routing, Allow, immediate refusals and pipelined boundaries independently."""
from socket import create_connection, IPPROTO_TCP, TCP_NODELAY
from select import select
from http.client import parse_headers
from tests.direct_checks import DIRECT, NEXT, server

READ=('GET','HEAD','OPTIONS')
WRITE=('POST','OPTIONS')
SWITCH=('GET','OPTIONS')
ROUTES={'/health':READ,'/authority':READ,'/status/204':READ,'/status/205':READ,'/status/304':READ,
        '/echo':WRITE,'/stream':WRITE,'/trailers':WRITE,'/handoff':SWITCH,'/missing':()}
VERBS=('GET','HEAD','POST','OPTIONS','get','PATCH','EXT-1')
FIXED=b'Content-Length: 3\r\n'
CHUNKS=b'Transfer-Encoding: chunked\r\n'
HOST=b'Host: local.test\r\n'

def receive(r,code,allow=(),body=b'',size=None,close=False):
    start=r.readline()
    assert start.startswith(f'HTTP/1.1 {code} '.encode()),(start,code)
    h=parse_headers(r)
    assert h.get_all('Allow',[])==([', '.join(allow)] if allow else []),h.items()
    assert (h.get('Connection','').lower()=='close')==close,h.items()
    if code in (204,304):
        assert 'Transfer-Encoding' not in h and 'Content-Length' not in h,h.items()
    elif h.get('Transfer-Encoding')=='chunked':
        assert code==200 and 'Content-Length' not in h and not body
        assert r.read(5)==b'0\r\n\r\n'
    else:
        assert h.get_all('Content-Length')==[str(len(body) if size is None else size)],h.items()
        assert r.read(len(body))==body

def exchange(port,wire,code,allow=(),body=b'',size=None,close=False):
    with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        s.sendall(wire+(b'' if close else NEXT))
        try:
            receive(r,code,allow,body,size,close)
            if not close: receive(r,200,body=b'ok\n',close=True)
            assert r.read()==b''
        except Exception as exc:
            raise AssertionError((port,wire[:150],exc)) from exc

def split_refusal(port):
    # In the first case wait for a final response with the body withheld.
    # In the second, check every cut through the trailers and the next request.
    start=b'POST /health HTTP/1.1\r\n'+HOST+CHUNKS
    waiting=start+b'Expect: 100-continue\r\n\r\n'
    drained=start+b'\r\n3\r\nabc\r\n0\r\nX-Tag: end\r\n\r\n'+NEXT
    count=0
    for wire,early in ((waiting,True),(drained,False)):
        for cut in range(1,len(wire)):
            with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
                s.setsockopt(IPPROTO_TCP,TCP_NODELAY,1)
                s.sendall(wire[:cut])
                if cut==(len(waiting) if early else len(drained)-len(NEXT))-1:
                    assert not select([s],[],[],.06)[0],(port,cut,'decision before LF')
                s.sendall(wire[cut:])
                receive(r,405,READ,close=early)
                if not early: receive(r,200,body=b'ok\n',close=True)
                assert r.read()==b''
                count+=1
    print(port,count,'two-write schedules through early 405 or drained reuse passed')

def check(port):
    cases=0
    for path,allowed in ROUTES.items():
        for verb in VERBS:
            if path=='/handoff' and verb=='GET': continue # separate upgrade tests
            code=(501 if verb not in VERBS[:4] else 404 if not allowed else
                  405 if verb not in allowed else 204 if verb=='OPTIONS' else
                  204 if path=='/status/204' else 205 if path=='/status/205' else 200)
            allow=allowed if code==405 or (verb=='OPTIONS' and code==204) else ()
            data={'/health':b'ok\n','/status/304':b'ok\n','/authority':b'local.test'}.get(path,b'') if code==200 else b''
            for prefix in ('','http://local.test'):
                start=f'{verb} {prefix}{path}?probe HTTP/1.1\r\n'.encode()+HOST
                exchange(port,start+b'\r\n',code,allow,b'' if verb=='HEAD' else data,len(data))
                cases+=1
            if code<400: continue
            for framing,content in [(FIXED,b'abc'),(CHUNKS,b'3\r\nabc\r\n0\r\nX-Note: done\r\n\r\n')]:
                # No body arrives until invited. An early refusal must retire this connection.
                exchange(port,start+framing+b'Expect: 100-continue\r\n\r\n',code,allow,close=True)
                exchange(port,start+framing+b'\r\n'+content,code,allow)
                cases+=2
    # The protocol must validate the envelope before applying resource policy.
    start=b'POST /health HTTP/1.1\r\n'
    for fields in [FIXED, HOST+FIXED+CHUNKS, HOST+CHUNKS+b'\r\nZ']:
        exchange(port,start+fields+b'\r\n',400,close=True)
        cases+=1
    exchange(port,start+HOST+FIXED+b'Expect: custom\r\n\r\n',417,close=True)
    exchange(port,b'HEAD http://selected/authority HTTP/1.1\r\n'+HOST+b'\r\n',200,size=8)
    print(port,cases+2,'method, Allow, Expect, HEAD and reuse cases passed')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port):
            check(port)
            split_refusal(port)
