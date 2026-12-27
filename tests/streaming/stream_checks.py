"""Loopback duplex conformance. The second block is withheld until the first returns."""
from contextlib import ExitStack
from http.client import parse_headers
from socket import create_connection, SHUT_WR
from tests.framing.cycle import LIMIT
from tests.interop import DLL, RATTLE, server

HEAD = b"POST /stream HTTP/1.1\r\nHost: local.test\r\n"
NEXT = HEAD+b"Content-Length: 3\r\nConnection: close\r\n\r\nend"

def response(reader, status):
    line = reader.readline()
    assert line.startswith(b"HTTP/1.1 %d "%status), line
    fields = parse_headers(reader)
    if status == 200:
        assert fields.get_all("Transfer-Encoding")==["chunked"], str(fields)
        assert "Content-Length" not in fields
    return fields

def block(reader):
    line = reader.readline()
    assert line.endswith(b"\r\n"), line
    size = int(line,16)
    assert 0 <= size <= 8192, size
    data = reader.read(size)
    assert len(data)==size and reader.read(2)==b"\r\n"
    return data

def receive(reader, expected):
    got = bytearray()
    while len(got)<len(expected):
        part = block(reader)
        assert part, "premature final chunk"
        got.extend(part)
    assert got==expected, (len(got),len(expected))

def interrupted(sock, reader):
    sock.shutdown(SHUT_WR)
    try:
        first = reader.read(1)
    except ConnectionResetError:
        return
    assert first == b"", ("unexpected data after interrupted input", first)

def trailer_eof(port):
    with create_connection(("127.0.0.1",port),timeout=6) as sock, sock.makefile("rb") as reader:
        sock.sendall(HEAD+b"Transfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n")
        response(reader,200)
        receive(reader,b"abc")
        # The payload and last chunk have arrived. Withhold the trailer terminator.
        sock.sendall(b"0\r\nX-Final: unfinished\r\n")
        interrupted(sock, reader)
    print(port,"did not complete a response after EOF in trailers")

def check(port, chunked, expect, abort):
    a = b"\x00first\r\n\xff"
    b = bytes(range(256))*257
    total = len(a)+len(b)
    coding = b"Transfer-Encoding: chunked" if chunked else b"Content-Length: %d"%total
    start = HEAD+coding+b"\r\n"+(b"Expect: 100-continue\r\n" if expect else b"")+b"\r\n"
    with create_connection(("127.0.0.1",port),timeout=6) as sock, sock.makefile("rb") as r:
        sock.sendall(start)
        if expect:
            response(r,100)
        sock.sendall((b'%x\r\n'%total if chunked else b"")+a)
        response(r,200)
        receive(r,a)
        if abort:
            interrupted(sock,r)
            return
        sock.sendall(b)
        receive(r,b)
        if chunked:
            sock.sendall(b"\r\n0\r\nX-Final: ok\r\n\r\n"+NEXT)
        else:
            sock.sendall(NEXT)
        assert block(r)==b""
        assert response(r,200)["Connection"].lower()=="close"
        receive(r,b"end")
        assert block(r)==b"" and r.read(1)==b""

def isolation(port):
    # Hold two live uploads open while a third connection completes.
    with ExitStack() as stack:
        pending = []
        for prefix in [b"aa",b"bb"]:
            sock = stack.enter_context(create_connection(("127.0.0.1",port),timeout=5))
            r = stack.enter_context(sock.makefile("rb"))
            sock.sendall(HEAD+b"Content-Length: 4\r\nConnection: close\r\n\r\n"+prefix)
            response(r,200)
            receive(r,prefix)
            pending.append((sock,r,prefix))
        check(port,False,False,False)
        for sock,r,prefix in reversed(pending):
            sock.sendall(prefix.upper())
            receive(r,prefix.upper())
            assert block(r)==b"" and r.read(1)==b""
    print(port,"completed an independent exchange during two stalled uploads")

def mixed(port):
    # All four combinations of delivery and framing. The last reply
    # must close even though the adjacent request used a different route.
    with create_connection(("127.0.0.1",port),timeout=10) as sock, sock.makefile("rb") as reader:
        bodies = []
        requests = []
        for i in range(1,LIMIT+2):
            body = bytes([i%256,0,255,13,10])+b"prefix"*(i%5)
            bodies.append(body)
            start = HEAD if i%2==0 else HEAD.replace(b"/stream",b"/echo")
            if i%4 < 2:
                wire = b"Content-Length: %d\r\n\r\n"%len(body)+body
            else:
                wire = b"Transfer-Encoding: chunked\r\n\r\n%x\r\n"%len(body)+body+b"\r\n0\r\nX-End: ok\r\n\r\n"
            requests.append(start+wire)
        sock.sendall(b"".join(requests))
        for i,body in enumerate(bodies[:LIMIT],1):
            if i%2==0:
                fields = response(reader,200)
                receive(reader,body)
                assert block(reader)==b""
            else:
                line = reader.readline()
                assert line.startswith(b"HTTP/1.1 200 "), (port,i,line)
                fields = parse_headers(reader)
                assert fields.get_all("Content-Length")==[str(len(body))]
                assert reader.read(len(body))==body
            assert (fields.get("Connection","").lower()=="close") == (i==LIMIT), (port,i)
        try:
            assert reader.read(1)==b""
        except ConnectionResetError:
            pass
    print(port,f"preserved one ordered {LIMIT}-request budget across mixed routes and framing")

if __name__=="__main__":
    for cmd,port in [(["dotnet",DLL],18090),(["comparison/blood-http/wire"],18091),([RATTLE],18092)]:
        with server(cmd,port):
            mixed(port)
            isolation(port)
            trailer_eof(port)
            for chunked in (False,True):
                for expect,abort in [(False,False),(True,False),(False,True)]:
                    check(port,chunked,expect,abort)
                print(port,"chunked" if chunked else "fixed","passed duplex prefix, Expect, pipeline and interrupted upload")
