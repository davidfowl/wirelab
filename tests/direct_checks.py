from tests.framing.authority import check_authority
from tests.interop import server, RATTLE
from tests.framing.cycle import check_cycle
from tests.framing.pipeline import check_pipeline
from tests.framing.length_checks import check_lengths
from socket import create_connection, IPPROTO_TCP, TCP_NODELAY
from http.client import parse_headers
from tests.streaming import stream_checks as stream

CS = ["dotnet","direct/csharp/bin/Release/net11.0/Direct.dll","serve"]
BLOOD = ["direct/blood/wire","serve"]
DIRECT = [(CS,18094),(BLOOD,18095),([RATTLE],18092)]

POST=b"POST /echo HTTP/1.1\r\nHost: local.test\r\n"
NEXT=b"GET /health HTTP/1.1\r\nHost: local.test\r\nConnection: close\r\n\r\n"
TE=b"Transfer-Encoding: chunked\r\n\r\n"

def boundaries(port):
    data=b"a\x00\xff\r\n"
    cases=[
        POST+b"Content-Length: 05, 5\r\n\r\n"+data,
        POST+TE+b'5;key="a;\\"b"\r\n'+data+b"\r\n0;end\r\nX-End: yes\r\n\r\n",
    ]
    runs=0
    targets=[
        (b"GET http://[::1]:80/authority?q=%2F HTTP/1.1\r\nHost: unused\r\n\r\n",b"[::1]:80"),
        (b"GET /authority HTTP/1.1\r\nHost: [::ffff:192.0.2.1]\r\n\r\n",b"[::ffff:192.0.2.1]"),
    ]
    for wire,expected in [(msg,data) for msg in cases]+targets:
        for i in range(len(wire)+1):
            with create_connection(("127.0.0.1",port),timeout=4) as sock, sock.makefile("rb") as reader:
                sock.setsockopt(IPPROTO_TCP,TCP_NODELAY,1)
                sock.sendall(wire[:i])
                sock.sendall(wire[i:]+NEXT)
                for payload in [expected,b"ok\n"]:
                    assert reader.readline().startswith(b"HTTP/1.1 200 "), (port,i)
                    assert parse_headers(reader).get_all("Content-Length")==[str(len(payload))]
                    assert reader.read(len(payload))==payload
                assert reader.read(1)==b""
            runs+=1
    print(port,"passed",runs,"two-write schedules with exact next response")

def rejected(port):
    for wire in (
        b"GET http://good/authority HTTP/1.1\r\n\r\n",
        b"GET http://good/authority HTTP/1.1\r\nHost: good\r\nHost: good\r\n\r\n",
        b"GET http://good/authority HTTP/1.1\r\nHost: [::1]bad\r\n\r\n",
        POST+b"Host: other\r\n\r\n",
        POST+b"Content-Length: 0\r\n"+TE+b"0\r\n\r\n",
        POST+TE+b'1;key="unfinished\r\na\r\n0\r\n\r\n',
        POST+TE+b"1\r\na\r\n0\r\nContent-Length: 1\r\n\r\n",
        POST+TE+b"1\r\na!\r\n0\r\n\r\n",
    ):
        with create_connection(("127.0.0.1",port),timeout=4) as sock, sock.makefile("rb") as reader:
            sock.sendall(wire+NEXT)
            status=reader.readline()
            assert status.startswith(b"HTTP/1.1 400 "), (port,wire,status)
            fields=parse_headers(reader)
            assert fields["Connection"].lower()=="close" and fields["Content-Length"]=="0"
            try:
                assert reader.read(1)==b""
            except ConnectionResetError:
                pass
    print(port,"closed on eight invalid messages without dispatching the suffix")

def check(cmd,port):
    with server(cmd,port):
        check_authority(port,direct=True)
        check_cycle(port)
        check_pipeline(port)
        check_lengths(port)
        boundaries(port)
        rejected(port)
        stream.mixed(port)
        stream.isolation(port)
        stream.trailer_eof(port)
        for chunked in (False,True):
            for expect,abort in [(False,False),(True,False),(False,True)]:
                stream.check(port,chunked,expect,abort)
        print(port,"passed fixed and chunked streaming, Expect and interruption")

if __name__=="__main__":
    for cmd,port in DIRECT:
        check(cmd,port)
