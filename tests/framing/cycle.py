"""Independent raw-response assertions, on loopback servers owned by this test."""
import socket
import http.client

# Requests on one connection. The last reply says that it is the last.
LIMIT = 1000

def check_cycle(port):
    host = b" HTTP/1.1\r\nHost: localhost\r\n\r\n"
    get = b"GET /health" + host
    # A zero chunk after a bodyless response would corrupt the next status line.
    with socket.create_connection(("127.0.0.1",port),timeout=8) as sock, sock.makefile("rb") as reader:
        sock.sendall(b"POST /echo"+host+b"GET /status/204"+host+b"GET /status/304"+host[:-2]+b"If-None-Match: *\r\n\r\n"+get)
        for code in (200,204,304,200):
            line = reader.readline()
            assert line.startswith(f"HTTP/1.1 {code} ".encode()), (code,line)
            fields = http.client.parse_headers(reader)
            if code == 204:
                assert "Content-Length" not in fields and "Transfer-Encoding" not in fields, str(fields)
        assert reader.read(3) == b"ok\n"
    with socket.create_connection(("127.0.0.1",port),timeout=8) as sock, sock.makefile("rb") as reader:
        for i in range(1,LIMIT+1):
            sock.sendall(get)
            status = reader.readline()
            assert status.startswith(b"HTTP/1.1 200 "), (port,i,status)
            fields = http.client.parse_headers(reader)
            assert (fields.get("Connection","").lower()=="close") == (i==LIMIT), (port,i,str(fields))
            assert reader.read(3)==b"ok\n"
        assert reader.read(1)==b""
    print(port, f"passed bodyless pipeline and exact {LIMIT}-request lifetime")
    if port == 18090:
        with socket.create_connection(("127.0.0.1",port),timeout=8) as sock, sock.makefile("rb") as reader:
            sock.sendall(b"GET /stream"+host+get)
            assert reader.readline().startswith(b"HTTP/1.1 200 ")
            assert http.client.parse_headers(reader)["Transfer-Encoding"] == "chunked"
            data = bytearray()
            while True:
                size = int(reader.readline(),16)
                data.extend(reader.read(size))
                assert reader.read(2) == b"\r\n"
                if not size: break
            assert data == b"firstsecond"
            assert reader.readline().startswith(b"HTTP/1.1 200 ")
            http.client.parse_headers(reader)
            assert reader.read(3) == b"ok\n"
        print(port,"passed empty application write and final chunk boundary")
