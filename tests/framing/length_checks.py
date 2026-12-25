"""Local fixed-length tests. All traffic goes to the three test listeners."""
from http.client import parse_headers
from socket import create_connection

def exchange(port, values, payload=b"abc", pipeline=False):
    head = "POST /echo HTTP/1.1\r\nHost: local.test\r\n"
    head += "".join("Content-Length: "+v+"\r\n" for v in values)+"\r\n"
    with create_connection(("127.0.0.1",port),timeout=10) as sock, sock.makefile("rb") as r:
        sock.sendall(head.encode("ascii")+payload)
        if pipeline:
            sock.sendall(b"GET /health HTTP/1.1\r\nHost: local.test\r\nConnection: close\r\n\r\n")
        status = r.readline()
        assert status.startswith(b"HTTP/1.1 "), (port,values,status)
        code = int(status.split()[1])
        fields = parse_headers(r)
        if code == 200:
            assert fields.get_all("Content-Length") == [str(len(payload))],(port,values,str(fields))
            assert r.read(len(payload)) == payload
            if pipeline:
                assert r.readline().startswith(b"HTTP/1.1 200 ")
                assert parse_headers(r)["Content-Length"]=="3"
                assert r.read(3)==b"ok\n"
        else:
            assert fields.get("Connection","").lower()=="close", (port,values,str(fields))
            r.read()
        return code

def check_pipeline_gate(port):
    # Neither fixed body octets nor chunk data may be interpreted as fields.
    data = b"Content-Length: +3\r\n\r\n"
    for chunked in (False, True):
        first = b"POST /echo HTTP/1.1\r\nHost: local.test\r\n"
        if chunked:
            first += b"Transfer-Encoding: chunked\r\n\r\n%x\r\n"%len(data)+data+b"\r\n0\r\n\r\n"
        else:
            first += b"Content-Length: %d\r\n\r\n"%len(data)+data
        second = b"POST /echo HTTP/1.1\r\nHost: local.test\r\ncOnTeNt-LeNgTh:\t+3\r\n\r\nabc"
        with create_connection(("127.0.0.1",port),timeout=10) as s, s.makefile("rb") as r:
            s.sendall(first+second)
            assert r.readline().startswith(b"HTTP/1.1 200 "),port
            assert int(parse_headers(r)["Content-Length"]) == len(data)
            assert r.read(len(data)) == data
            assert r.readline().startswith(b"HTTP/1.1 400 "),port
            assert parse_headers(r).get("Connection","").lower()=="close"
            r.read()
    print(port,"preserved header-like payload and rejected signed next length in both pipelines")

def check_lengths(port):
    # Our three servers refuse any repeated length (spec/FRAMING.md). The
    # older comparison fixture on 18091 still takes two equal lines.
    cases = [
        (["0"], b"", 200),
        (["3"], b"abc", 200),
        (["0003"], b"abc", 200),
        (["3, 3"], b"abc", 400),
        (["3","3"], b"abc", 200 if port == 18091 else 400),
        (["3","4"], b"abc", 400),
        (["3,4"], b"abc", 400),
        (["+3"], b"abc", 400),
        (["-0"], b"", 400),
        (["-3"], b"abc", 400),
        ([""], b"abc", 400),
        (["18446744073709551616"], b"", 413 if port in (18092,18094,18095) else 400),
        (["16777217"], b"", 413),
    ]
    for values,payload,expected in cases:
        result = exchange(port,values,payload,expected==200)
        assert result == expected, (port,values,expected,result)
    check_pipeline_gate(port)
    print(port,"matched",len(cases),"fixed length expectations")
    payload = bytes(range(256))*65536
    assert exchange(port,[str(len(payload))],payload,True)==200
    print(port,"echoed exact 16 MiB and preserved next response")


if __name__ == "__main__":
    from tests.interop import DLL, RATTLE, server
    for cmd,port in [(["dotnet",DLL],18090),(["comparison/blood-http/wire"],18091),([RATTLE],18092)]:
        with server(cmd,port):
            check_lengths(port)
