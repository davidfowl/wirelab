"""Status 205 has no content. HTTP/1.1 still frames it, unlike 204."""
import select,socket,subprocess
from http.client import parse_headers
from tests.direct_checks import DIRECT,NEXT
from tests.client.responses import DIRECT_CLIENTS,ADDR,request
from tests.interop import port_lock,server
from tests.streaming.handoff_checks import scripted
from tests.client.client_pipeline import peer,result,process,CLOSE,HINT,EMPTY
from tests.client.retry_checks import finish,serial

HEAD=b'HTTP/1.1 205 Reset Content\r\n'
FIX=b'Content-Length: 0\r\n\r\n'
CH=b'Transfer-Encoding: chunked\r\n\r\n'
TRAIL=b'0;end=yes\r\nX-Note: done\r\n\r\n'
ONE=b'Content-Length: 1\r\n\r\nx'
NONEMPTY=CH+b'1\r\nx\r\n0\r\n\r\n'
OK=b'205 0\n'

def listeners(port):
    for method in ('GET','HEAD'):
        for target in ('/status/205','http://local.test/status/205?query'):
            with socket.create_connection(('127.0.0.1',port),timeout=5) as s,s.makefile('rb') as r:
                s.sendall(f'{method} {target} HTTP/1.1\r\nHost: local.test\r\n\r\n'.encode()+NEXT)
                line=r.readline()
                assert line.startswith(b'HTTP/1.1 205 '),(line,port)
                h=parse_headers(r)
                assert h.get_all('Content-Length')==['0'] and 'Transfer-Encoding' not in h
                assert r.readline().startswith(b'HTTP/1.1 200 ')
                assert parse_headers(r)['Content-Length']=='3' and r.read()==b'ok\n'
    print(port,'four persistent 205 responses, exact next status line')

def pipeline(listener,cmd,method,first,valid,successor=True):
    verbs=[method]+(['GET'] if successor else [])
    with process(cmd,verbs) as p,peer(listener) as (s,r):
        for i,v in enumerate(verbs,1): request(r,v,i)
        s.sendall(HEAD+first+(CLOSE if successor else b''))
        s.shutdown(socket.SHUT_WR)
        result(p,OK+(b'200 1\nz' if successor else b'') if valid else b'',0 if valid else 1)

def once(listener,cmd,wire,valid):
    port=str(listener.getsockname()[1])
    with subprocess.Popen(cmd+['request',port,'GET','/sample'],stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        try:
            with peer(listener) as (s,r):
                assert r.readline()==b'GET /sample HTTP/1.1\r\n'
                parse_headers(r)
                s.sendall(HEAD+wire)
                s.shutdown(socket.SHUT_WR)
                result(p,OK if valid else b'',0 if valid else 1)
        finally:
            if p.poll() is None: p.kill()

def close_boundary(listener,cmd):
    # A GET with no TE or CL owns every remaining octet until EOF.
    # The same header block on HEAD leaves the next response untouched.
    for fields in (b'', b'Connection: close\r\n'):
        for tail in (b'', b'H', CLOSE):
            with process(cmd,['GET','HEAD','GET']) as p:
                with peer(listener) as (s,r):
                    for i,m in enumerate(('GET','HEAD','GET'),1): request(r,m,i)
                    s.sendall(HINT+HEAD+fields+b'\r\n')
                    # A bounded observation, backed by positive EOF and suffix checks.
                    assert not select.select([listener,p.stdout],[],[],.05)[0],cmd
                    if tail: s.sendall(tail)
                    s.shutdown(socket.SHUT_WR)
                if tail:
                    finish(listener,p,b'',1)
                else:
                    with peer(listener) as (s,r):
                        serial(r,s,'HEAD',2)
                        s.sendall(EMPTY)
                        serial(r,s,'GET',3)
                        s.sendall(CLOSE)
                        finish(listener,p,OK+b'204 0\n200 1\nz',0)
    with process(cmd,['HEAD','GET']) as p,peer(listener) as (s,r):
        request(r,'HEAD',1)
        request(r,'GET',2)
        s.sendall(HINT+HEAD+b'\r\n'+CLOSE)
        finish(listener,p,OK+b'200 1\nz',0)
    print(cmd,'205 EOF: two serial recoveries, four content refusals, one HEAD successor')

def clients(listener,cmd):
    close_boundary(listener,cmd)
    for method,wire in [('GET',FIX),('GET',CH+TRAIL),('HEAD',CH),('HEAD',FIX),('HEAD',b'\r\n')]:
        pipeline(listener,cmd,method,wire,True)
    for wire in (ONE,NONEMPTY): pipeline(listener,cmd,'GET',wire,False)
    for wire,valid in [(b'\r\n',True),(b'\r\nx',False),(CH+TRAIL,True)]:
        pipeline(listener,cmd,'GET',wire,valid,False)
    for k in range(len(TRAIL)):
        pipeline(listener,cmd,'GET',CH+TRAIL[:k],False,False)
    for wire in (FIX,CH+TRAIL,b'\r\n'): once(listener,cmd,wire,True)
    for wire in (ONE,NONEMPTY,b'\r\nx'): once(listener,cmd,wire,False)
    for width in (1,8192):
        scripted(listener,cmd,'connect',HEAD,True,width)
    print(cmd,'two CONNECT transfers, 10 pipeline cases,',len(TRAIL),'proper chunk-end cuts and six one-shot outcomes')

if __name__=='__main__':
    for cmd,port in DIRECT:
        with server(cmd,port): listeners(port)
    with port_lock(ADDR[1]), socket.create_server(ADDR) as listener:
        listener.settimeout(8)
        for cmd in DIRECT_CLIENTS: clients(listener,cmd)
