"""Replies made from a file (#417). See "Can a handler reply with a file?" in spec/CONNECTIONS.md.

    python3 -m tests.server.file_replies.checks [C#|Blood|Rattle|PROGRAM]
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import parse_headers
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time

from tests.interop import server
from tests.library.consumers import request, response

PORT = 18197
PROGRAMS = {"C#": ["dotnet", "tests/server/file_replies/csharp/bin/Release/net11.0/Files.dll"], "Blood": ["tests/server/file_replies/blood/files"], "Rattle": ["src/rattle/bazel-bin/files"]}
DATA = b"".join(hashlib.sha256(b"%d" % n).digest() for n in range(1 << 18))  # 8 MiB
SMALL = 5000
# One byte, a page, around the copy's block, and far past the socket buffers.
PARTS = [(0, 1), (0, 4096), (4095, 2), (7, 65535), (7, 65536), (7, 65537), (1, len(DATA) - 1), (0, len(DATA)), (len(DATA), 0)]


def target(what, offset=0, length=0):
    return b"/%s/%d/%d" % (what, offset, length)


def connect(window=None):
    peer = socket.socket()
    if window:
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, window)
    peer.settimeout(10)
    peer.connect(("127.0.0.1", PORT))
    return peer


def held(process, file):
    """How many times the server has the file open."""
    count = 0
    for link in Path(f"/proc/{process.pid}/fd").iterdir():
        try:
            count += os.readlink(link) == str(file)
        except FileNotFoundError:
            pass
    return count


def given_back(process, file, after, slow=0):
    # C# and Rattle keep one open to share. Blood is given a path each time.
    kept = process.kept + slow
    limit = time.monotonic() + 3
    while (count := held(process, file)) != kept:
        assert time.monotonic() < limit, f"{after}: {count - process.kept} files left open instead of {slow}" if slow else f"{after}: {count - kept} files left open"
        time.sleep(.01)


def whole(*_):
    """Every part byte for byte, with HEAD before it and another request behind it."""
    for what in b"part", b"shared":
        with connect() as peer, peer.makefile("rb") as reader:
            for offset, length in PARTS:
                peer.sendall(request(b"HEAD", target(what, offset, length)) + request(b"GET", target(what, offset, length)) * 2)
                response(reader, 200, DATA[offset:offset + length], head=True)
                response(reader, 200, DATA[offset:offset + length])
                response(reader, 200, DATA[offset:offset + length])


def framing(*_):
    """In one chunk before trailers, after an early hint and for an HTTP/1.0 client."""
    length = 200_000
    with connect() as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", target(b"trailers", 3, length), b"TE: trailers\r\nConnection: TE\r\n") + request(b"GET", target(b"hints", 3, length)))
        assert reader.readline().startswith(b"HTTP/1.1 200 ")
        assert parse_headers(reader)["Transfer-Encoding"] == "chunked"
        assert reader.readline() == b"%x\r\n" % length
        assert reader.read(length) == DATA[3:3 + length], "wrong bytes"
        ending = b"\r\n0\r\nX-Note: end\r\n\r\n"
        assert reader.read(len(ending)) == ending
        assert reader.readline().startswith(b"HTTP/1.1 103 ")
        parse_headers(reader)
        response(reader, 200, DATA[3:3 + length])
    with connect() as peer, peer.makefile("rb") as reader:
        peer.sendall(b"GET " + target(b"part", 3, length) + b" HTTP/1.0\r\nHost: a\r\n\r\n")
        response(reader, 200, DATA[3:3 + length])
        assert reader.read() == b""


def refused(*_):
    """Nothing of a file that cannot be sent whole. The reply is a plain 500."""
    for method, path in [(b"GET", target(b"part", 1, len(DATA))), (b"HEAD", target(b"part", 1, len(DATA))),
                         (b"GET", target(b"part", len(DATA) + 1, 0)), (b"GET", target(b"unusable", 0, 5)),
                         (b"GET", target(b"unsendable", 0, 5)), (b"GET", target(b"field", 0, 5))]:
        with connect() as peer, peer.makefile("rb") as reader:
            peer.sendall(request(method, path))
            assert (line := reader.readline()).startswith(b"HTTP/1.1 500 "), (path, line)
    for status in 204, 304:
        with connect() as peer, peer.makefile("rb") as reader:
            peer.sendall(request(b"GET", target(b"status", 0, status)) + request(b"GET", target(b"part", 0, 5)))
            assert reader.readline().startswith(b"HTTP/1.1 %d " % status)
            assert "Content-Length" not in parse_headers(reader)
            response(reader, 200, DATA[:5])


def missing(*_):
    """Only Blood opens a path itself. The 404 keeps no field of the reply that failed."""
    with connect() as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", target(b"missing")) + request(b"HEAD", target(b"missing")) + request(b"GET", target(b"rest", 5)))
        assert "X-Stale" not in response(reader, 404, b"")
        response(reader, 404, b"", head=True)
        response(reader, 200, DATA[5:])


def shrinks(process, file):
    """A file that loses its end after the head leaves a reply that is visibly short."""
    with connect(4096) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", target(b"part", 0, len(DATA))) + request(b"GET", b"/health"))
        assert reader.readline().startswith(b"HTTP/1.1 200 ")
        parse_headers(reader)
        time.sleep(.1)
        # What the kernel queued already may still name these pages.
        os.truncate(file, len(DATA) // 2)
        try:
            body = reader.read()
        except ConnectionResetError:
            body = b""
        finally:
            file.write_bytes(DATA)
        assert len(body) < len(DATA), "the reply looks complete"
        assert b"HTTP/1.1" not in body, "a second reply followed"


def slow(process, file):
    """Clients that stop reading hold up nobody, and lose the reply at the write deadline."""
    peers = [connect(4096) for _ in range(40)]
    for peer in peers:
        peer.sendall(request(b"GET", target(b"part", 0, len(DATA))))
    time.sleep(.2)
    for _ in range(20):
        start = time.monotonic()
        with connect() as peer, peer.makefile("rb") as reader:
            peer.sendall(request(b"GET", target(b"part", 0, SMALL)))
            response(reader, 200, DATA[:SMALL])
        assert time.monotonic() - start < .5, "a small reply waited"
    # The last small reply can reach us just before its file closes.
    given_back(process, file, "small replies", slow=len(peers))
    given_back(process, file, "write deadline")
    for peer in peers:
        peer.close()


def leaves(process, file):
    """Clients that reset in the middle."""
    for _ in range(30):
        peer = connect(4096)
        peer.sendall(request(b"GET", target(b"part", 0, len(DATA))))
        assert peer.recv(100)
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        peer.close()
    given_back(process, file, "resets")
    whole()


def late(process, file):
    """The handler returns its file after the server gave up on it. Only C# gives up on one."""
    with connect() as peer:
        peer.sendall(request(b"GET", target(b"late", 0, SMALL)))
        while peer.recv(100):
            pass
    # It opens the file 900 ms after the request.
    time.sleep(.6)
    given_back(process, file, "late handler")


def crowded(*_):
    """Small parts for a client that reads late, so that writes end anywhere in a head or a part."""
    parts = [(turn * 7919, 7800 + turn % 193) for turn in range(900)]
    with connect(4096) as peer, peer.makefile("rb") as reader:
        peer.sendall(b"".join(request(b"GET", target(b"part", *part)) for part in parts))
        time.sleep(.2)
        for offset, length in parts:
            response(reader, 200, DATA[offset:offset + length])


def together(*_):
    """Many clients on one shared file, each with its own place in it."""
    def client(number):
        with connect() as peer, peer.makefile("rb") as reader:
            for turn in range(20):
                offset = (number * 7919 + turn * 104729) % 1_000_000
                peer.sendall(request(b"GET", target(b"shared", offset, 300_000)))
                response(reader, 200, DATA[offset:offset + 300_000])
    with ThreadPoolExecutor(24) as pool:
        list(pool.map(client, range(24)))


CASES = whole, framing, crowded, refused, shrinks, slow, leaves, late, missing, together


def traced(program, file, length):
    """The server's calls on the file, and those that send a head, for one reply."""
    with tempfile.NamedTemporaryFile() as log:
        with server([*program, str(PORT), str(file)], PORT) as process:
            trace = subprocess.Popen(["strace", "-f", "-y", "-qq", "-e", "trace=sendfile,pread64,sendto,sendmsg", "-o", log.name, "-p", str(process.pid)],
                                     stderr=subprocess.DEVNULL)
            time.sleep(1)
            with connect() as peer, peer.makefile("rb") as reader:
                peer.sendall(request(b"GET", target(b"part", 0, length)))
                response(reader, 200, DATA[:length])
            trace.terminate()
            trace.wait()
        # .NET reads its own files too.
        trace = Path(log.name).read_text().splitlines()
        lines = [line for line in trace if f"<{file}>" in line]
        heads = [line for line in trace if '"HTTP/1.1 200 ' in line and "Content-Length: 0" not in line]
    return lines, heads


def without_copy(program, file, more):
    """The kernel does the work. The server reads none of a large file itself.
    A small one shares a packet with the head. C# and Rattle say with the head
    that more follows. Blood reads the small file and sends both in one call."""
    lines, heads = traced(program, file, len(DATA))
    assert any("sendfile(" in line for line in lines), "sendfile was not used"
    assert not any("pread64(" in line for line in lines), "the server read the file"
    if not more:
        _, heads = traced(program, file, SMALL)
    joined = [line for line in heads if ("MSG_MORE" if more else f"iov_len={SMALL}}}") in line]
    assert heads and joined == heads, f"the head left alone: {heads}"


def peak(process):
    """The most memory the server held itself. The pages of the file are not in it."""
    lines = Path(f"/proc/{process.pid}/status").read_text().splitlines()
    return sum(int(line.split()[1]) >> 10 for line in lines if line.startswith("RssAnon"))


def past_32_bits(program, folder):
    """A file of more than 4 GiB, whole and as one chunk before trailers. It is full of holes."""
    file, size, ending = folder / "long", (4 << 30) + 9, b"theend"
    with file.open("wb") as out:
        out.seek(size - len(ending))
        out.write(ending)
    with server([*program, str(PORT), str(file), "long"], PORT) as process:
        with connect() as peer, peer.makefile("rb") as reader:
            peer.sendall(request(b"GET", target(b"part", size - 9, 9)))
            response(reader, 200, bytes(3) + ending)
            before = peak(process)
            for what, fields in (b"part", b""), (b"trailers", b"TE: trailers\r\nConnection: TE\r\n"):
                peer.sendall(request(b"HEAD", target(what, 0, size)) + request(b"GET", target(what, 0, size), fields))
                assert reader.readline().startswith(b"HTTP/1.1 200 ")
                assert parse_headers(reader)["Content-Length"] == str(size)
                assert (line := reader.readline()).startswith(b"HTTP/1.1 200 "), line
                length = parse_headers(reader)["Content-Length"]
                if fields:
                    length = int(reader.readline(), 16)
                assert int(length) == size, length
                left, buffer = size, memoryview(bytearray(1 << 20))
                while left:
                    count = reader.readinto(buffer[:min(left, len(buffer))])
                    assert count, f"{left} bytes are missing"
                    left -= count
                assert bytes(buffer[count - len(ending):count] if count >= len(ending) else buffer[:count]).endswith(ending[-count:]), "wrong end"
                if fields:
                    assert reader.read(20) == b"\r\n0\r\nX-Note: end\r\n\r\n"
            grown = peak(process) - before
            assert grown < 16, f"the server grew by {grown} MiB"
            peer.sendall(request(b"GET", target(b"part", 0, 5)))
            response(reader, 200, bytes(5))
    file.unlink()


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "C#"
    program = PROGRAMS.get(name, [name])
    skipped = {"Blood": [late], "Rattle": [late, missing]}.get(name, [missing])
    cases = [case for case in CASES if case not in skipped]
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder).resolve() / "data"
        file.write_bytes(DATA)
        for mode in [], ["copy"]:
            with server([*program, str(PORT), str(file), *mode], PORT) as process:
                process.kept = held(process, file)
                for case in cases:
                    case(process, file)
                    given_back(process, file, case.__name__)
                assert process.poll() is None
            print(f"{'copied' if mode else 'kernel'}: {len(cases)} cases passed", flush=True)
        without_copy(program, file, more=name != "Blood")
        past_32_bits(program, file.parent)
    print("sendfile used, the file never read into the process, and more than 4 GiB sent")


if __name__ == "__main__":
    main()
