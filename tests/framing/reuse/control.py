"""A server with one of the three mistakes of vigil/models/reuse.vigil.

    python control.py stale_target|stale_host|drop_readahead PORT

Like the real servers here, each reply repeats the target and the authority
the handler saw. The mistake changes what that is."""
import socket
import sys


def serve(port, mistake):
    with socket.create_server(("127.0.0.1", port)) as listener:
        while True:
            peer, _ = listener.accept()
            with peer:
                route = host = None
                buffer = b""
                while piece := peer.recv(4096):
                    buffer += piece
                    while b"\r\n\r\n" in buffer:
                        head, buffer = buffer.split(b"\r\n\r\n", 1)
                        lines = head.split(b"\r\n")
                        target = lines[0].split(b" ")[1]
                        named = dict(line.split(b": ", 1) for line in lines[1:])
                        if route is None or mistake != "stale_target":
                            route = target
                        if host is None or mistake != "stale_host":
                            host = named[b"host"]
                        body = route + b" " + host
                        peer.sendall(b"HTTP/1.1 200 OK\r\ncontent-length: %d\r\n\r\n%s" % (len(body), body))
                        if mistake == "drop_readahead":
                            buffer = b""


if __name__ == "__main__":
    serve(int(sys.argv[2]), sys.argv[1])
