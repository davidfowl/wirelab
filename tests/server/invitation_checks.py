"""HTTP/1.1 origin Expect tests with a client that can withhold its body."""
from itertools import product
from select import select
from socket import create_connection
from http.client import parse_headers
from tests.direct_checks import DIRECT, POST, NEXT, server

CRLF=b'\r\n'
WAIT=b'100-cOntInUE'
UNKNOWN=b'a-pony'
ONE=b'Content-Length: 1\r\n'
CHUNKS=b'Transfer-Encoding: chunked\r\n'

def head(lines, framing):
    return POST+b''.join(b'Expect: '+value+CRLF for value in lines)+framing+CRLF

def response(r,code):
    status=r.readline()
    assert status.startswith(b'HTTP/1.1 %d '%code),(status,code)
    return parse_headers(r)

def attempt(port,lines,framing,first,split=None,early=False):
    request=head(lines,framing)
    wire=b'1\r\nz\r\n0\r\n\r\n' if framing==CHUNKS else b'z' if framing==ONE else b''
    with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        if split is not None:
            s.sendall(request[:split])
            if split==len(request)-1:
                assert not select([s],[],[],.05)[0],(port,'response before final LF',lines)
            request=request[split:]
        if first>=400:
            # Withhold all content. Inspect the first status, including any interim.
            s.sendall(request)
            h=response(r,first)
            assert h['Connection']=='close' and h['Content-Length']=='0' and r.read()==b''
            return
        if first==100:
            s.sendall(request+(wire[:1] if early else b''))
            h=response(r,100)
            assert 'Transfer-Encoding' not in h and 'Content-Length' not in h
            s.sendall((wire[1:] if early else wire)+NEXT)
        else:
            s.sendall(request+wire+NEXT)
        # A second interim would shift the following final responses.
        h=response(r,200)
        expected=b'z' if wire else b''
        assert h['Content-Length']==str(len(expected)) and r.read(len(expected))==expected
        assert response(r,200)['Content-Length']=='3' and r.read()==b'ok\n'

def check(port):
    count=0
    for size in range(1,4):
        for members in product([b'',WAIT,UNKNOWN],repeat=size):
            for separators in product([False,True],repeat=size-1):
                lines=[members[0]]
                for separate,value in zip(separators,members[1:]):
                    if separate: lines.append(value)
                    else: lines[-1]+=b' ,\t'+value
                for framing in (b'',b'Content-Length: 0\r\n',ONE,CHUNKS):
                    first=417 if UNKNOWN in members else 100 if WAIT in members and framing in (ONE,CHUNKS) else 200
                    attempt(port,lines,framing,first)
                    count+=1
    for other in (b'x=token',b'x="a,100-continue"',b'x="a\\",b" ; ;p="a;b";',
                  b'100-continue=x',b'x="\xff";p="\t"',b'x=y;;,100-continue'):
        attempt(port,[WAIT,other,WAIT],ONE,417)
    for bad in (b'=x',b'x=',b'x= y',b'x =y',b'x=a;k',b'x=a;k= b',b'x=y;a =b',
                b'100-continue;bad',b'x="a',b'x="a\\',b'x="a"x',b'x="a",=b',b'x y'):
        attempt(port,[WAIT,UNKNOWN,bad],ONE,400)
    attempt(port,[WAIT,UNKNOWN],ONE+CHUNKS,400)
    attempt(port,[b','*7,b','*8+WAIT],CHUNKS,100)
    attempt(port,[b','*8,b','*8+WAIT],CHUNKS,400)
    attempt(port,[WAIT,WAIT],ONE,100,early=True)
    runs=0
    for lines,code in (([WAIT+b',100-continue'],100),([WAIT,b'x="a,b"'],417)):
        for i in range(1,len(head(lines,ONE))):
            attempt(port,lines,ONE,code,i)
            runs+=1
    print(port,count,'list/framing combinations and',runs,'two-write splits passed with grammar, precedence and early content checks')

if __name__=='__main__':
    for launch,port in DIRECT:
        with server(launch,port): check(port)
