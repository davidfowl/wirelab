"""Exact loopback observations for trailer visibility and serialization."""
from http.client import parse_headers
from socket import create_connection,create_server,SHUT_WR
from select import select
from subprocess import run,Popen,PIPE
from tests.direct_checks import DIRECT, NEXT, TE, server
from tests.client.responses import DIRECT_CLIENTS, ADDR

TRACE=b'x-trace:client\r\nx-trace:done\r\n'
PAYLOAD=b'\x00a\r\n\xff'
START=b'POST /trailers HTTP/1.1\r\nHost: local.test\r\nX-Trace: before\r\n'
OFFER=b'Connection: TE\r\nTE: trailers\r\n'
FIELDS=b'X-Trace: a\r\nX-Other: hidden\r\nx-TRACE:\t\xffb \t\r\n'
TAGS=b'x-trace:a\r\nx-trace:\xffb\r\n'
PREFIX=b'5\r\n'+PAYLOAD+b'\r\n0;fin\r\n'
BAD=[b'Host: x',b'Content-Length: 0',b'Connection: close',b'Transfer-Encoding: chunked',
     b'Upgrade: x',b'TE: trailers',b'Trailer: X',b'Expect: 100-continue',b'Authorization: test',
     b'Proxy-Authorization: test',b'Content-Type: x',b'Content-Encoding: x',b' folded',b'NoColon']
TAIL=b'\r\n'

def report(body,trailers):
    return str(len(body)).encode()+b'\n'+body+trailers+TAIL

def check_server(port):
    for offer,expected in [(OFFER,TAGS),(b'',b''),(b'TE: trailers\r\n',b''),
                           (OFFER+b'Connection: X-Trace\r\n',b'')]:
        with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
            s.sendall(START+offer+TE+PREFIX+FIELDS+b'\r')
            assert not select([s],[],[],.04)[0],(port,'premature response')
            s.sendall(b'\n'+NEXT)
            assert r.readline().startswith(b'HTTP/1.1 200 ')
            h=parse_headers(r)
            assert h.get('Trailer')==('X-Trace' if expected else None)
            assert h['Transfer-Encoding']=='chunked' and not h.get('X-Trace')
            wire=b'5\r\n'+PAYLOAD+b'\r\n0\r\n'+expected+TAIL
            assert r.read(len(wire))==wire,port
            assert r.readline().startswith(b'HTTP/1.1 200 ')
            assert parse_headers(r)['Content-Length']=='3' and r.read()==b'ok\n'
    for bad in BAD:
        with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
            s.sendall(START+OFFER+TE+PREFIX+FIELDS+bad+TAIL+TAIL+NEXT)
            assert r.readline().startswith(b'HTTP/1.1 400 '),(port,bad)
            h=parse_headers(r)
            assert h['Connection']=='close' and h['Content-Length']=='0' and r.read()==b''
    print(port,'passed four negotiation and timing cases and',len(BAD),'trailer refusals')

def exact_width(port):
    # Field-value colons, empty values, tab and obs-text must survive normalization.
    fields=b'X-Trace:'+b'a'*8184+TAIL+b'X-Trace:\r\nX-Trace:  a:b\t\xff  \r\n'
    expected=b'x-trace:'+b'a'*8184+TAIL+b'x-trace:\r\nx-trace:a:b\t\xff\r\n'
    assert len(fields.split(TAIL)[0])==8192
    wire=START+OFFER+TE+b'0\r\n'+fields+TAIL
    with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        s.sendall(wire+START+OFFER+TE+b'0\r\n\r\n'+NEXT)
        for block in (expected,b''):
            assert r.readline().startswith(b'HTTP/1.1 200 '),port
            h=parse_headers(r)
            assert h.get('Trailer')==('X-Trace' if block else None)
            assert r.readline()==b'0\r\n'
            assert r.read(len(block)+2)==block+TAIL
        assert r.readline().startswith(b'HTTP/1.1 200 ')
        assert parse_headers(r)['Content-Length']=='3' and r.read()==b'ok\n'
    print(port,'preserved maximum line, embedded colon and empty value, then cleared trailers')

def check_client(listener,cmd):
    for tail in [TAIL,b'',b'\r']+[b+TAIL+TAIL for b in BAD]:
        with Popen(cmd+['trailers','18093'],stdin=PIPE,stdout=PIPE,stderr=PIPE) as p:
            p.stdin.close()
            with listener.accept()[0] as s,s.makefile('rb') as r:
                s.settimeout(5)
                assert r.readline()==b'POST /trailers HTTP/1.1\r\n'
                head=parse_headers(r)
                assert head['TE']=='trailers' and 'TE' in head['Connection'].split(', ')
                assert head['Trailer']=='X-Trace' and head['Transfer-Encoding']=='chunked'
                assert not head.get('Expect') and r.readline()==b'0\r\n'
                assert parse_headers(r).get_all('X-Trace')==['client','done']
                s.sendall(b'HTTP/1.1 200 OK\r\nX-Trace: before\r\n'+TE+PREFIX+FIELDS)
                if tail==TAIL:
                    assert not select([p.stdout],[],[],.05)[0],(cmd,'premature publication')
                s.sendall(tail)
                s.shutdown(SHUT_WR)
                code=p.wait(timeout=6)
                got=p.stdout.read()
                if tail==TAIL:
                    assert code==0 and got==report(PAYLOAD,b'x-trace:a\r\nx-other:hidden\r\nx-trace:\xffb\r\n'),(cmd,got)
                else:
                    assert code==1 and not got,(cmd,tail,code,got)
    print(cmd,'isolated response trailers, withheld final LF and rejected',len(BAD)+2,'invalid endings')

if __name__=='__main__':
    for launch,port in DIRECT:
        with server(launch,port):
            check_server(port)
            exact_width(port)
            for cmd in DIRECT_CLIENTS:
                for data in (b'',PAYLOAD,bytes(range(256))*257):
                    p=run(cmd+['trailers',str(port)],input=data,capture_output=True,timeout=9)
                    assert p.returncode==0 and p.stdout==report(data,TRACE),(cmd,port,len(data),p.stderr,p.stdout[:80])
                print(port,cmd,'passed empty, binary and multi-chunk trailer exchange')
    with create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in DIRECT_CLIENTS: check_client(listener,cmd)
