"""Non-switch informational replies retain the method and close indication."""
from socket import create_server
from http.client import parse_headers
import select,subprocess
from tests.client.upload_checks import FIRST,take,OK as SUCCESS
from tests.client.client_pipeline import HINT,EMPTY,peer,process,result
from tests.client.responses import ADDR,DIRECT_CLIENTS,request,OK
from tests.client.dispatch_checks import FIVE,DATA

LAST=b'HTTP/1.1 199 Interim\r\n\r\n'
CLOSING=b'HTTP/1.1 103 Early Hints\r\nConnection: close\r\n\r\n'

def threshold(listener,cmd,changed=False):
    with process(cmd,['HEAD','GET']) as p,peer(listener) as (s,r):
        request(r,'HEAD',1)
        request(r,'GET',2)
        s.sendall(LAST+FIVE+EMPTY)
        result(p,b'199 0\n200 5\nHTTP/' if changed else b'200 0\n204 0\n')

def exercise(listener,cmd):
    threshold(listener,cmd)
    # Cover every non-switch 1xx at both reader settings, split into
    # compliant local windows of at most sixteen notices.
    statuses=[n for n in range(100,200) if n!=101]
    for method in ('HEAD','GET'):
        for i in range(0,len(statuses),16):
            with process(cmd,[method,'GET']) as p,peer(listener) as (s,r):
                request(r,method,1)
                request(r,'GET',2)
                prefix=b''.join(f'HTTP/1.1 {n} Interim\r\n\r\n'.encode() for n in statuses[i:i+16])
                body=DATA if method=='GET' else b''
                s.sendall(prefix+FIVE+body+EMPTY)
                result(p,(b'200 5\n'+DATA if body else b'200 0\n')+b'204 0\n')
        with process(cmd,[method]) as p,peer(listener) as (s,r):
            request(r,method,1)
            s.sendall(HINT*16+LAST+EMPTY)
            result(p,b'',1)
    for pos in (0,7,15):
        for coalesced in (False,True):
            with process(cmd,['HEAD','GET']) as p,peer(listener) as (s,r):
                request(r,'HEAD',1)
                request(r,'GET',2)
                s.sendall(HINT*pos+CLOSING+(FIVE+EMPTY if coalesced else b''))
                # Keep the origin open. Waiting for another response must fail this test.
                try: assert r.read(1)==b''
                except ConnectionResetError: assert coalesced
                result(p,b'',1)
            assert not select.select([listener],[],[],0)[0]
    upload(listener,cmd,100,expect_body=True,close=False)
    for status in (100,103,199): upload(listener,cmd,status)
    print(cmd,'99 non-switch statuses for both methods, 17th refused, terminal close at three positions, six bytes on an open 100 and zero on close')

def upload(listener,cmd,status,expect_body=False,close=True):
    with subprocess.Popen(cmd+['upload','18093'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        try:
            p.stdin.write(FIRST)
            p.stdin.close()
            p.stdin=None
            with listener.accept()[0] as s,s.makefile('rb') as r:
                s.settimeout(5)
                assert r.readline()==b'POST /echo HTTP/1.1\r\n'
                fields=parse_headers(r)
                assert fields['Expect'].lower()=='100-continue'
                closing=f'HTTP/1.1 {status} Interim\r\nConnection: x\r\nConnection: ClOsE\r\n\r\n'.encode()
                s.sendall(HINT+(closing if close else b'HTTP/1.1 100 Continue\r\n\r\n'))
                if expect_body:
                    assert status==100
                    data=bytearray()
                    while part:=take(r): data.extend(part)
                    assert data==FIRST
                    s.sendall(SUCCESS)
                    result(p,b'ok')
                else:
                    assert r.read(1)==b''
                    result(p,b'',1)
        finally:
            if p.poll() is None: p.kill()

if __name__=='__main__':
    with create_server(ADDR) as listener:
        listener.settimeout(7)
        for cmd in DIRECT_CLIENTS: exercise(listener,cmd)
