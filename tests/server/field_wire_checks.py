"""Raw field-line conformance for our direct listeners on loopback."""
from http.client import parse_headers
from socket import create_connection
from tests.direct_checks import DIRECT, POST, NEXT, TE, server
from collections import Counter
from string import ascii_letters,digits

TOKEN=(ascii_letters+digits+"!#$%&'*+-.^_`|~").encode('ascii')
def examples():
    for n in range(256):
        b=bytes([n])
        # A colon in the middle ends the name early. The next colon then
        # belongs to the value. At the start it would leave the name empty.
        yield 'first',b+b'Proof: a',n in TOKEN
        yield 'middle',b'X'+b+b'Proof: a',n in TOKEN or n==58
        yield 'value',b'X: a'+b+b':b',n==9 or n>=32 and n!=127
    for raw in (b'X:', b'X:\t ', b'X:a:b:c', b'X: a\r\nx: b'):
        yield 'valid',raw,True
    for raw in (b': a',b'X :a',b'X\t:a',b'X',b' X:a',b'X:a\r\n b'):
        yield 'invalid',raw,False

def run(port):
    counts=Counter()
    for kind,prefix in [('head',POST),('trailer',POST+TE+b'0\r\n')]:
        for position,raw,ok in examples():
            with create_connection(('127.0.0.1',port),timeout=5) as s, s.makefile('rb') as r:
                s.sendall(prefix+raw+b'\r\n\r\n'+NEXT)
                status=r.readline()
                expected=200 if ok else 400
                assert status.startswith(b'HTTP/1.1 %d '%expected),(port,kind,position,raw,status)
                headers=parse_headers(r)
                assert headers['Content-Length']=='0'
                if ok:
                    assert r.readline().startswith(b'HTTP/1.1 200 ')
                    assert parse_headers(r)['Content-Length']=='3' and r.read(3)==b'ok\n'
                else:
                    assert headers['Connection'].lower()=='close'
                assert r.read(1)==b''
                counts[kind,expected]+=1
    print(port,dict(counts),'one exact follow-up on success and EOF in every case',flush=True)
if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): run(port)
