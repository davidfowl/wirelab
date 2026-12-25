"""Loopback companions to BloodIR.regroup. Sender cuts can coalesce over TCP."""
import hashlib
from pathlib import Path
import socket
import sys
from contextlib import ExitStack
from tests.direct_checks import DIRECT, POST, NEXT, server
from tests.framing.transfer_checks import fields, CHUNK, EXT, listener
from http.client import parse_headers

def check(port):
    count=0
    for pair in [(CHUNK,CHUNK),(CHUNK,EXT),(EXT,CHUNK)]:
        for lines in ([b', '.join(pair)],list(pair)):
            for length in (b'',b'Content-Length: 0\r\n',b'Content-Length: invalid\r\n'):
                # One final chunked establishes a boundary. The application
                # cannot decode the custom coding, so the server returns 501.
                # Only on one line. A second Transfer-Encoding line is refused.
                status=501 if pair==(EXT,CHUNK) and not length and len(lines)==1 else 400
                head=POST+fields(lines)+length+b'Expect: 100-continue\r\n\r\n'
                for cut in range(len(head)+1):
                    with socket.create_connection(('127.0.0.1',port),timeout=5) as s, s.makefile('rb') as r:
                        s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                        s.sendall(head[:cut])
                        s.sendall(head[cut:])
                        first=r.readline()
                        assert first.startswith(b'HTTP/1.1 %d '%status),(port,head,cut,first)
                        h=parse_headers(r)
                        assert h['Connection'].lower()=='close' and h['Content-Length']=='0'
                        assert r.read(1)==b''
                    count+=1
    print(port,count,'sender cuts across 18 requests, exact final status, no grant, empty response and EOF')

def recover(port):
    # Hold the client write sides open even after reading the server FIN.
    # Each listener has at most eight workers. A ninth request must succeed.
    with ExitStack() as held:
        for i in range(9):
            sock=held.enter_context(socket.create_connection(('127.0.0.1',port),timeout=4))
            sock.sendall(NEXT+NEXT)
            r=held.enter_context(sock.makefile('rb'))
            assert r.readline().startswith(b'HTTP/1.1 200 ')
            h=parse_headers(r)
            assert h['Connection'].lower()=='close'
            assert r.read()==b'ok\n',(port,i)
    print(port,'served nine connections while client write sides stayed open, one reply per pair')

def run(targets=DIRECT,repeat_chains=True):
    for cmd,port in targets:
        binary=cmd[1] if cmd[0]=='dotnet' else cmd[0]
        print(binary,hashlib.sha256(Path(binary).read_bytes()).hexdigest())
        with server(cmd,port):
            if repeat_chains: listener(port)
            check(port)
            recover(port)

if __name__=='__main__': run(repeat_chains='--cuts-only' not in sys.argv)
