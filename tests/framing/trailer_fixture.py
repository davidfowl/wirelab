"""Independent wire expectations for the Lean trailer serializer."""
import json
from pathlib import Path
import socket
import sys
from http.client import parse_headers
from tests.framing.trailer_checks import START, OFFER
from tests.direct_checks import DIRECT, TE, NEXT, server
from tests.client.responses import ADDR, DIRECT_CLIENTS, OK, request
from tests.client.client_pipeline import process,peer,result,EMPTY

DATA=b'\0\r\n'+bytes(range(17))
TRAILERS=b'x-trace:a:b\r\nx-trace:\xff\r\n'

def verify(wire,extended=False):
    if extended:
        assert wire==(b'3;x="a\\";\xff"\r\n\0\r\n\r\n11;f\r\n'+bytes(range(17))+b'\r\n0;z=""\r\n'+TRAILERS+b'\r\n')
    else:
        assert wire==(b'3\r\n\0\r\n\r\n11\r\n'+bytes(range(17))+b'\r\n0\r\n'+TRAILERS+b'\r\n')
    # A server refuses a chunk extension (spec/FRAMING.md), so the extended
    # body is replayed to the clients only.
    for launch,port in ([] if extended else DIRECT):
        with server(launch,port):
            for cut in range(len(wire)+1):
                with socket.create_connection(('127.0.0.1',port),timeout=6) as s,s.makefile('rb') as r:
                    s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                    s.sendall(START+OFFER+TE+wire[:cut])
                    s.sendall(wire[cut:]+NEXT)
                    assert r.readline().startswith(b'HTTP/1.1 200 ')
                    assert parse_headers(r)['Trailer']=='X-Trace'
                    expected=b'14\r\n'+DATA+b'\r\n0\r\n'+TRAILERS+b'\r\n'
                    assert r.read(len(expected))==expected,(port,cut)
                    assert r.readline().startswith(b'HTTP/1.1 200 ')
                    assert parse_headers(r)['Content-Length']=='3' and r.read()==b'ok\n'
            print(port,len(wire)+1,'two-write schedules on the Lean body preserved the following request')
    with socket.create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in DIRECT_CLIENTS:
            for width in [1,7,4096]:
                with process(cmd,['GET','GET']) as p,peer(listener) as (s,r):
                    request(r,'GET',1)
                    request(r,'GET',2)
                    msg=OK+TE+wire+EMPTY
                    for i in range(0,len(msg),width): s.sendall(msg[i:i+width])
                    result(p,b'200 20\n'+DATA+b'204 0\n')
            print(cmd,'accepted Lean trailer fixture at three write widths with exact next response')

if __name__=='__main__': verify(bytes(json.loads(Path(sys.argv[1]).read_text())), "--extended" in sys.argv)
