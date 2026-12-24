"""Independent position-set oracle for the direct immutable GET fixture."""
from http.client import parse_headers
from itertools import product
from socket import create_connection,IPPROTO_TCP,TCP_NODELAY
from tests.direct_checks import DIRECT,server,NEXT
from tests.server.condition_checks import START,WAIT,CHUNKS,TAG,OTHER,WEAK,exchange,response
from tests.server.validator_checks import BEFORE,EQUAL,AFTER,MODIFIED,spellings

DATA=b'ok\n'
R=b'Range: bytes='
I=b'If-Range: '
CR=b'\r\n'

def observe(port,fields,status,part=None,guarded=False,cut=0,wait=False,body=b'',path=b'/health',data=DATA):
    wire=START.replace(b'/health',path)+fields+(WAIT if wait else b'')+CR
    close=wait and status==416
    if not close: wire+=(b'abc' if wait else body)+NEXT
    with create_connection(('127.0.0.1',port),timeout=8) as s,s.makefile('rb') as r:
        try:
            if cut:
                s.setsockopt(IPPROTO_TCP,TCP_NODELAY,1)
                s.sendall(wire[:cut])
            if wait and not close:
                head,rest=wire.split(CR+CR,1)
                s.sendall(head+CR+CR)
                assert r.readline()==b'HTTP/1.1 100 Continue\r\n' and r.readline()==CR
                s.sendall(rest)
            else: s.sendall(wire[cut:])
            line=r.readline()
            assert line.startswith(f'HTTP/1.1 {status} '.encode()),line
            h=parse_headers(r)
            content=data if status==200 else b''
            span=[]
            if status==206:
                a,b=part
                span=[f'bytes {a}-{b}/{len(data)}']
                content=data[a:b+1]
            elif status==416: span=[f'bytes */{len(data)}']
            assert h.get_all('Content-Range',[])==span,h.items()
            assert h.get_all('Content-Length',[])==[str(len(content))],h.items()
            assert h.get_all('Accept-Ranges',[])==([] if status==416 else ['bytes']),h.items()
            assert h.get_all('ETag',[])==([] if status==416 else [TAG.decode()]),h.items()
            assert h.get_all('Last-Modified',[])==([EQUAL.decode()] if status==200 or status==206 and not guarded else []),h.items()
            assert len(h.get_all('Date',[]))==1 and 'Transfer-Encoding' not in h
            assert (h.get('Connection','').lower()=='close')==close
            assert r.read(len(content))==content
            if not close: response(r,200,True,True,len(data),data)
            assert r.read()==b''
        except Exception as exc:
            raise AssertionError((port,fields[:140],status,part,cut,exc)) from exc

def check(port):
    # Derive expected results from membership of each octet, without parsing the wire.
    choices=[]
    for a in range(6):
        choices.append((f'{a}-', {i for i in range(3) if i>=a}))
        choices.append((f'-{a}', {i for i in range(3) if i+a>=3}))
        for b in range(a,6):
            choices.append((f'{a}-{b}', {i for i in range(3) if a<=i<=b}))
    count=0
    for (x,xs),(y,ys) in product(choices,repeat=2):
        positions=xs|ys
        observe(port,R+(x+', '+y).encode()+CR,206 if positions else 416,
                (min(positions),max(positions)) if positions else None)
        count+=1
    for value in [TAG,*spellings(MODIFIED)]:
        observe(port,I+value+CR+R+b'1-1'+CR,206,(1,1),True)
        observe(port,R+b'4-'+CR+I+value+CR,416)
    for value in [OTHER,WEAK,b'*',BEFORE,AFTER,b'',TAG+b', '+TAG,TAG+CR+I+TAG]:
        for member in [b'0-0',b'9-']:
            observe(port,R+member+CR+I+value+CR,200)
    big=b'9'*4000
    for bad in [b'',b'-',b'1--',b'+1-2',b'1- 2',b'1 -2',b'2-1',b'-x',b'1-2,x',
                b'1-2,99-98',b'1-2,'+big+b'-'+big[:-1],b','*17+b'0-',b'0-,'*16+b'0-',
                b'0-0'+CR+R+b'1-2']:
        observe(port,R+bad+CR,200)
    observe(port,b'Range: items=0-1'+CR,200)
    for value in (b'1-2, 3-4', b'1-2, '):
        observe(port,b'Range: '+value+CR,200)
        observe(port,R+value+CR,206,(1,2))
    observe(port,I+TAG+CR,200)
    observe(port,R+b'0-,'*15+b'0-'+CR,206,(0,2))
    observe(port,R+b','*16+b'1-'+CR,206,(1,2))
    observe(port,R+big+b'-'+big+CR,416)
    observe(port,R+b'-'+big+CR,206,(0,2))
    observe(port,R+b'00001-'+big+CR,206,(1,2))
    observe(port,b'rAnGe: ByTeS=,\t1-1 , -0,'+CR,206,(1,1),path=b'/status/304')
    observe(port,R+b'-1'+CR,206,(2,2),wait=True)
    observe(port,R+b'-0'+CR,416,wait=True)
    observe(port,R+b'-0'+CR+I+WEAK+CR,200,wait=True)
    observe(port,R+b'4-'+CR+CHUNKS,416,body=b'1\r\nx\r\n0\r\n\r\n')
    for name in (b'Range',b'If-Range'):
        exchange(port,CHUNKS,400,content=b'0\r\n'+name+b': x\r\n\r\n',close=True)
    for member in (b'-0',b'0-0'):
        fields=R+member+CR
        exchange(port,fields,200,b'HEAD')
        exchange(port,fields,200,path=b'/authority')
        exchange(port,fields,204,b'OPTIONS')
        exchange(port,fields+b'If-None-Match: *'+CR,304)
        exchange(port,fields+b'If-Match: '+WEAK+CR,412)
        exchange(port,fields+b'If-Modified-Since: '+EQUAL+CR,304)
        exchange(port,fields+b'If-Unmodified-Since: '+BEFORE+CR,412)
    fields=R+b'4-,0-0,-1'+CR+I+TAG+CR+CHUNKS
    body=b'1\r\nx\r\n0\r\nX-End: ok\r\n\r\n'
    splits=len(START+fields+CR+body+NEXT)-1
    for cut in range(1,splits+1): observe(port,fields,206,(0,2),True,cut,body=body)
    print(port,count,'range pairs, large decimals, limits, validators, 100, 206, 416 and',splits,'two-write schedules passed')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): check(port)
