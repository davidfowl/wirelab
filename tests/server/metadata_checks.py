"""Exact line accounting, using only loopback listeners owned by this test."""
from socket import create_connection
from http.client import parse_headers
from tests.direct_checks import DIRECT, POST, NEXT, TE, server

def encoded(charge):
    # Leading zeros fill the size line. A server refuses a chunk extension
    # (spec/FRAMING.md), so zeros are the only padding a request has left.
    line=b"0"*(charge-5)+b"1"
    assert len(line)+4==charge
    return line+b"\r\nz\r\n"

def check(port):
    # 127 * 8192 + 8187 + five bytes for 0 CRLF CRLF is exactly 1 MiB.
    for delta in (-1,0,1):
        body=encoded(8192)*127+encoded(8187+delta)+b"0\r\n\r\n"
        assert len(body)-128==(1<<20)+delta
        with create_connection(("127.0.0.1",port),timeout=10) as sock, sock.makefile("rb") as r:
            sock.sendall(POST+TE+body+NEXT)
            status=r.readline()
            headers=parse_headers(r)
            if delta>0:
                assert status.startswith(b"HTTP/1.1 400 "), (status,port)
                assert headers["Connection"].lower()=="close"
            else:
                assert status.startswith(b"HTTP/1.1 200 "), (status,port)
                assert headers["Content-Length"]=="128" and r.read(128)==b"z"*128
                assert r.readline().startswith(b"HTTP/1.1 200 ")
                assert parse_headers(r)["Content-Length"]=="3" and r.read(3)==b"ok\n"
            assert r.read(1)==b""
    print(port,"passed chunk metadata limit minus one, exact limit and one over")

if __name__=="__main__":
    for cmd,port in DIRECT:
        with server(cmd,port): check(port)
