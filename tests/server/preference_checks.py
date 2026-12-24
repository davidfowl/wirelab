"""Request TE membership, quality grammar and framing independence."""
from socket import create_connection
from http.client import parse_headers
from tests.direct_checks import DIRECT, NEXT, TE, server
from tests.framing.trailer_checks import START, PREFIX, FIELDS, TAGS, PAYLOAD, TAIL

CONN=b'Connection: TE\r\n'
def request(port, lines, grant, connection=CONN, framing=TE):
    head=START+b''.join(b'TE: '+x+TAIL for x in lines)+connection
    with create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
        if grant is None:
            s.sendall(head+b'Expect: 100-continue\r\n'+framing)
            status=r.readline()
            assert status.startswith(b'HTTP/1.1 400 '),(port,lines,status)
            assert parse_headers(r)['Connection']=='close' and r.read()==b''
            return
        s.sendall(head+framing+PREFIX+FIELDS+TAIL+NEXT)
        status=r.readline()
        assert status.startswith(b'HTTP/1.1 200 '),(port,lines,status)
        h=parse_headers(r)
        assert h.get('Trailer')==('X-Trace' if grant else None),(port,lines,h)
        assert h['Transfer-Encoding']=='chunked'
        wire=b'5\r\n'+PAYLOAD+b'\r\n0\r\n'+(TAGS if grant else b'')+TAIL
        assert r.read(len(wire))==wire
        assert r.readline().startswith(b'HTTP/1.1 200 ')
        assert parse_headers(r)['Content-Length']=='3' and r.read()==b'ok\n'

def check(port):
    for line in (b'',b'deflate',b'gzip;q=1',b'xtrailers',b'x;p=trailers',
                 b'x;p="foo,trailers,bar"',b'x;p="a\\",trailers,b"',b'trailers-extra'):
        request(port,[line],False)
    for lines in ([b'foo',b'bar, trailers'],[b'trailers, deflate;q=0.5'],[b'',b' gzip ; p = "a,;b"; Q=1.000',b'TrAiLeRs'],
                  [b'trailers',b'trailers'],[b'x;q=0,\ttrailers,',b'x;p="trailers"']):
        request(port,lines,True)
    request(port,[b'deflate,trailers'],False,b'')
    request(port,[b'deflate,trailers'],False,CONN+b'Connection: x-TRACE\r\n')
    request(port,[b','*7,b','*8+b'trailers'],True,framing=b'Transfer-Encoding: '+b','*16+b'chunked\r\n\r\n')
    request(port,[b','*8,b','*8+b'trailers'],None)
    bad=[b'chunked',b'CHUNKED;q=0',b'trailers;q=1',b'x;q=1;foo=y',b'x;Q=0;q=1',
         b'x;q =1',b'x;q= 1',b'x;p="unfinished',b'x;p="a"b',b'x;p',b'x;y=',b'x gzip']
    bad += [b'gzip;q='+q for q in (b'',b'"1"',b'1.001',b'0.0000',b'1.0000',b'.5',b'0x',
                                     b'00',b'-1',b'2',b'1.a',b'0..',b'1.0e0',b'+0.1')]
    for line in bad:
        request(port,[b'trailers',line],None)
    # Generate the entire finite language from RFC 9110 §12.4.2.
    values=[b'0',b'1',b'0.',b'1.']
    for digits in range(1,4):
        values.append(b'1.'+b'0'*digits)
        values.extend(b'0.'+str(i).zfill(digits).encode() for i in range(10**digits))
    assert len(set(values))==1117
    for i in range(0,len(values),100):
        request(port,[b', '.join(b'x;q='+v for v in values[i:i+100]),b'trailers'],True)
    print(port,'accepted all 1117 qvalues, verified membership and independent empty limits, refused',len(bad)+1,'invalid offers before Continue')

if __name__=='__main__':
    for launch,port in DIRECT:
        with server(launch,port): check(port)
