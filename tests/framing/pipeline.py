"""Ordered origin responses at and past the local keepalive limit."""
import socket
import http.client
from tests.framing.cycle import LIMIT

def check_pipeline(port):
    # Different lengths make a stale length as well as a swapped response observable.
    names = [f"request-{i}.test".encode("ascii") for i in range(1,LIMIT+2)]
    requests = [b"GET /authority HTTP/1.1\r\nHost: "+name+b"\r\n\r\n" for name in names]
    with socket.create_connection(("127.0.0.1",port),timeout=10) as s, s.makefile("rb") as reader:
        s.sendall(b"".join(requests))
        for index,name in enumerate(names[:LIMIT],1):
            line = reader.readline()
            assert line.startswith(b"HTTP/1.1 200 "), (port,index,line)
            headers = http.client.parse_headers(reader)
            assert not headers.get_all("Transfer-Encoding"), (port,index,headers)
            assert headers.get_all("Content-Length") == [str(len(name))], (port,index,str(headers))
            assert (headers.get("Connection","").lower()=="close") == (index==LIMIT), (port,index)
            assert reader.read(len(name)) == name, (port,index)
        try:
            assert reader.read(1) == b"", port
        except ConnectionResetError:
            # A peer may close with the surplus request still unread.
            pass
    print(port,f"passed ordered {LIMIT}-response prefix of {LIMIT+1} pipelined requests")
