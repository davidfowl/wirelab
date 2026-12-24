"""Independent tag outcomes and exact HTTP boundaries on the direct listeners."""
from http.client import parse_headers
from itertools import product
from select import select
from socket import create_connection, IPPROTO_TCP, TCP_NODELAY
from tests.direct_checks import DIRECT, NEXT, server

TAG=b'"ok,v1"'
WEAK=b'W/'+TAG
OTHER=b'"Ok,v1"'
# Physical field lines, strong hit, weak hit on the selected representation.
SETS=[([],False,False),([b'*'],True,True),([TAG],True,True),([WEAK],False,True),
      ([OTHER],False,False),([b'""'],False,False),([b',,'],False,False),
      ([OTHER,b'\t'+WEAK+b' , "A,B"'],False,True),
      ([WEAK,b'"\\", '+TAG+b', '],True,True),
      ([b'"\x80\xff", "off",'+WEAK+b', '+OTHER],False,True)]
START=b'GET /health HTTP/1.1\r\nHost: local.test\r\n'
WAIT=b'Content-Length: 3\r\nExpect: 100-continue\r\n'
CHUNKS=b'Transfer-Encoding: chunked\r\n'
BODY=b'3\r\nabc\r\n0\r\nX-End: yes\r\n\r\n'

def lines(name,values):
    return b''.join(name+b': '+v+b'\r\n' for v in values)

def response(r,status,tag=False,close=False,size=0,body=b''):
    start=r.readline()
    assert start.startswith(f'HTTP/1.1 {status} '.encode()),(start,status)
    h=parse_headers(r)
    assert (h.get('Connection','').lower()=='close')==close,h.items()
    assert h.get_all('ETag',[])==([TAG.decode()] if tag else []),h.items()
    assert h.get_all("Last-Modified",[])==(["Tue, 29 Feb 2000 12:34:56 GMT"] if tag and status==200 else []),h.items()
    assert len(h.get_all('Date',[]))==1
    assert 'Transfer-Encoding' not in h
    assert h.get_all('Content-Length',[])==([] if status in (304,204) else [str(size)]),h.items()
    if body: assert r.read(len(body))==body

def exchange(port,fields,status,method=b'GET',path=b'/health',content=b'',close=False,cut=0):
    head=START.replace(b'GET',method).replace(b'/health',path)+fields+b'\r\n'
    wire=head+content+(b'' if close else NEXT)
    with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        try:
            if cut:
                s.setsockopt(IPPROTO_TCP,TCP_NODELAY,1)
                s.sendall(wire[:cut])
                if cut==len(head)-1: assert not select([s],[],[],.05)[0]
            s.sendall(wire[cut:])
            tagged=path in (b'/health',b'/status/304') and status in (200,304)
            data=(b'ok\n' if tagged else b'local.test' if path==b'/authority' else b'abc') if status==200 else b''
            response(r,status,tagged,close,len(data),b'' if method==b'HEAD' else data)
            if not close: response(r,200,True,True,3,b'ok\n')
            assert r.read()==b''
        except Exception as exc:
            raise AssertionError((port,head,cut,status,exc)) from exc

def check(port):
    for (a,strong,_),(b,_,weak),verb in product(SETS,SETS,[b'GET',b'HEAD']):
        code=412 if a and not strong else 304 if weak else 200
        m=lines(b'If-Match',a)
        n=lines(b'iF-NoNe-MatCH',b)
        exchange(port,m+n if verb==b'GET' else n+m,code,verb)
    for name in (b'If-Match',b'If-None-Match'):
        for bad in ([b'*',TAG],[TAG,b'*'],[b'*',b'*'],[b'*,'],[b',*'],[b'W/ *'],[b'w/'+TAG],
                    [b'W/ '+TAG],[b'abc'],[b'"a b"'],[b'"unterminated'],[b'"x" "y"'],
                    [b'"a\tb"'],[TAG+b',junk'],[b','*16]):
            exchange(port,lines(name,bad),400,close=True)
        exchange(port,lines(name,[b','*15]),412 if name==b'If-Match' else 200)
        exchange(port,CHUNKS,400,content=b'0\r\n'+lines(name,[TAG])+b'\r\n',close=True)
    for b in range(256):
        legal=b==33 or 35<=b<=126 or 128<=b
        single=lines(b'If-None-Match',[b'"'+bytes([b])+b'"'])
        exchange(port,single,200 if legal else 400,close=not legal)
    m=lines(b'If-Match',[WEAK])
    n=lines(b'If-None-Match',[TAG])
    for path in (b'/echo',b'/stream',b'/trailers'):
        exchange(port,m+WAIT,412,b'POST',path,close=True)
        exchange(port,m+CHUNKS,412,b'POST',path,BODY)
    exchange(port,b'If-Match: *\r\n',412,b'POST',b'/echo')
    exchange(port,b'If-None-Match: *\r\nContent-Length: 3\r\n',200,b'POST',b'/echo',b'abc')
    exchange(port,n+WAIT,304,close=True)
    exchange(port,m+n+WAIT,412,close=True)
    exchange(port,n+b'Expect: other\r\n',417,close=True)
    exchange(port,n+CHUNKS+b'Content-Length: 1\r\n',400,close=True)
    exchange(port,n+CHUNKS,400,content=b'Z\r\n',close=True)
    exchange(port,n,200,path=b'/authority')
    exchange(port,b'If-None-Match: *\r\n',304,path=b'/authority')
    exchange(port,b'If-Match: *\r\n',200,path=b'/authority')
    exchange(port,b'If-Match: *\r\n',412,path=b'/status/204')
    exchange(port,n,304,path=b'/status/304')
    exchange(port,b'',200,path=b'/status/304')
    for method,path,code in [(b'GET',b'/missing',404),(b'POST',b'/health',405),
                             (b'PATCH',b'/health',501),(b'OPTIONS',b'/health',204),(b'OPTIONS',b'*',204)]:
        exchange(port,b'If-Match: bad\r\n',code,method,path)
    fields=lines(b'If-Match',[OTHER,TAG])+lines(b'If-None-Match',[WEAK])+CHUNKS
    count=len(START+fields+b'\r\n'+BODY+NEXT)-1
    for i in range(1,count+1):
        exchange(port,fields,304,content=BODY,cut=i)
    print(port,'200 ordered condition pairs, 256 tag octets, malformed fields, precedence, suppressed uploads and',count,'two-write schedules passed')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): check(port)
