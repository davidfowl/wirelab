"""Local HTTP/1.1 request classification and unsupported coding policy."""
from http.client import HTTPResponse
from socket import create_connection

def check_codings(port):
    # RFC 9112 §6.1: unsupported gzip before final chunked gets 501.
    # A second field can be refused earlier (Rattle request policy, #88).
    # Keep that decision independent of parsing a quoted comma in one field.
    split_fields, quoted_parameter = {
        18090: (501, 501),  # Kestrel middleware
        18091: (400, 400),  # Blood comparison fixture
        18092: (400, 501),  # Rattle wire
    }[port]
    cases = [
        (["ChUnKeD"], 200),
        (["chunked, gzip"], 400),
        (["gzip"], 400),
        (["chunked, chunked"], 400),
        (["chunked", "chunked"], 400),
        (["gzip, chunked"], 501),
        (["gzip", "chunked"], split_fields),
        (['ext;x="a,b", chunked'], quoted_parameter),
    ]
    for lines,expected in cases:
        fields = "".join("Transfer-Encoding: "+v+"\r\n" for v in lines)
        raw = "POST /echo HTTP/1.1\r\nHost: local.test\r\n"+fields+"\r\n"
        with create_connection(("127.0.0.1",port),timeout=6) as sock:
            sock.sendall(raw.encode("ascii")+b"0\r\n\r\n")
            with HTTPResponse(sock) as r:
                r.begin()
                assert r.status == expected, (port,lines,r.status,expected)
                if expected == 200:
                    assert r.read()==b""
                else:
                    assert r.will_close, (port,lines,"persistent error")
                    r.read()
                    assert sock.recv(1) == b"", (port,lines,"missing EOF")
    print(port,"passed",len(cases),"coding chain decisions including 7 server-initiated closes")

if __name__ == "__main__":
    from tests.interop import DLL, RATTLE, server
    for cmd,port in [(["dotnet",DLL],18090),(["comparison/blood-http/wire"],18091),([RATTLE],18092)]:
        with server(cmd,port):
            check_codings(port)
