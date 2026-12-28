"""A server written without care. holdout.py has to find fault with it, or a
clean result for anyone else would mean little. One client at a time, no
limits, no deadlines, and any head that looks roughly right."""
from email.utils import formatdate
import resource
import socket
import sys


def serve(peer):
    reader = peer.makefile("rb")
    while (first := reader.readline()):
        method, target = first.split()[:2]
        fields = {}
        while (line := reader.readline()).strip():
            name, _, value = line.partition(b":")
            fields[name.strip().lower()] = value.strip()
        if b"chunked" in fields.get(b"transfer-encoding", b""):
            body = b""
            while size := int(reader.readline(), 16):
                body += reader.read(size)
                reader.readline()
            while reader.readline().strip():
                pass
        else:
            body = reader.read(int(fields.get(b"content-length", 0)))
        found = target == b"/" or method == b"POST"
        reply = (body if method == b"POST" else b"Hello World!") if found else b"Not found"
        peer.sendall(b"HTTP/1.1 %s\r\nDate: %s\r\nContent-Length: %d\r\n\r\n" % (
            b"200 OK" if found else b"404 Not Found", formatdate(usegmt=True).encode(), len(reply)))
        if method != b"HEAD":
            peer.sendall(reply)
        if fields.get(b"connection") == b"close":
            return


resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))  # not the machine's memory too
listener = socket.create_server(("127.0.0.1", int(sys.argv[1])))
while True:
    connection, _ = listener.accept()
    with connection:
        try:
            serve(connection)
        except (OSError, ValueError):
            pass
