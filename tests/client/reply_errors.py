"""Direct-client policy checks. Keep prior messages, discard a failed staged reply."""
import socket
from tests.client.client_pipeline import HINT, EMPTY, HUGE, result, process, peer
from tests.client.responses import ADDR, DIRECT_CLIENTS, OK, request

BAD = [
    b"HTTP/1.1 103 Early Hints\r\nContent-Length: 0\r\n\r\n"+EMPTY,
    b"HTTP/1.1 204 No Content\r\nTransfer-Encoding: chunked\r\n\r\n",
    OK+b"Content-Length: +1\r\n\r\na",
    OK+b"Content-Length: 0, 2\r\n\r\n",
    OK+b"Content-Length: 1, 1\r\n\r\na",
    OK+b"Transfer-Encoding: chunked,\r\n\r\n0\r\n\r\n",
    OK+b"Transfer-Encoding: chunked\r\nContent-Length: 0\r\n\r\n0\r\n\r\n",
    OK+b"Transfer-Encoding: chunked\r\n\r\n1\r\na\r\n0\r\nContent-Length: 1\r\n\r\n",
    OK+b"Transfer-Encoding: chunked\r\n\r\n1\r\na!\r\n0\r\n\r\n",
    OK+HUGE,
    HINT*17+EMPTY,
    b"HTTP/1.1 101 Switching Protocols\r\n\r\n",
]
if __name__=="__main__":
    with socket.create_server(ADDR) as listener:
        listener.settimeout(6)
        for cmd in DIRECT_CLIENTS:
            for wire in BAD:
                with process(cmd,["GET","GET"]) as p, peer(listener) as (s,r):
                    request(r,"GET",1)
                    request(r,"GET",2)
                    s.sendall(EMPTY+wire)
                    s.shutdown(socket.SHUT_WR)
                    result(p,b"204 0\n",1)
            with process(cmd,["GET"]) as p, peer(listener) as (s,r):
                request(r,"GET",1)
                s.sendall(HINT*16+OK+b"Content-Length: 01\r\n\r\na")
                result(p,b"200 1\na")
            print(cmd,"kept exactly the complete prefix for",len(BAD),"rejected replies and accepted 16 hints")
