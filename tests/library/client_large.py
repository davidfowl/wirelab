"""Send and receive more than 4 GiB through each client, and check where its limits end (#411).

A client starts with a limit of 16 MiB in each direction. A caller can raise it for content
that is streamed. Content in memory stays at 16 MiB. The peak memory of the client must not
grow with the content.

usage: python -m tests.library.client_large [csharp|blood|rattle ...]"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import socket
import subprocess
import sys

from tests.library.clients import STREAMING

MIB = 1 << 20
HUGE = (4 << 30) + 3
MOST = 1 << 50
LIMIT = 20 * MIB
BLOCK = memoryview(b"x" * MIB)
SPARE = 16 * MIB
TIMEOUT = 100
CASES = []


def send(peer, count):
    while count:
        part = min(count, MIB)
        peer.sendall(BLOCK[:part])
        count -= part


def fixed(size, promise=None, cut=False):
    def reply(peer):
        peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % (size if promise is None else promise))
        send(peer, size)
        if cut:
            peer.shutdown(socket.SHUT_WR)
        elif promise is not None:
            peer.settimeout(10)  # The head alone is enough to refuse it.
    return reply


def until_close(size):
    def reply(peer):
        peer.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
        send(peer, size)
        peer.shutdown(socket.SHUT_WR)
    return reply


def chunked(size, width, extension=b"", line=None):
    def reply(peer):
        peer.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
        if line is not None:
            peer.sendall(line)
            return
        if width >= MIB:
            peer.sendall(b"%x\r\n" % width)
            send(peer, width)
            peer.sendall(b"\r\n0\r\n\r\n")
            return
        frame = b"%x%b\r\n%b\r\n" % (width, extension, b"x" * width)
        together = max(1, MIB // len(frame))
        whole, rest = divmod(size, width)
        for _ in range(whole // together):
            peer.sendall(memoryview(frame * together) if together < 2 else many[0])
        peer.sendall(frame * (whole % together))
        if rest:
            peer.sendall(b"%x\r\n%b\r\n" % (rest, b"x" * rest))
        peer.sendall(b"0\r\n\r\n")
    frame = b"%x%b\r\n%b\r\n" % (width, extension, b"x" * min(width, MIB))
    many = [frame * max(1, MIB // len(frame))]
    return reply


def upload(size, chunks):
    """Read the whole request and answer with what arrived."""
    def reply(peer, seen):
        count, tail = seen.count(b"x"), seen
        buffer = bytearray(MIB)
        while count < size or chunks and not tail.endswith(b"0\r\n\r\n"):
            got = peer.recv_into(buffer)
            if not got:
                return
            part = buffer[:got]
            count += part.count(b"x")
            tail = (tail + bytes(part[-8:]))[-8:]
        assert count == size, f"{count} of {size} arrived"
        peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
    reply.reads = True
    return reply


def case(name, order, size, answer, reply, request=LIMIT, response=LIMIT, silent=False):
    CASES.append((name, order, size, request, response, reply, answer, silent))


# Name, what the client does, its upload, what it says, and the peer.
case("more than 4 GiB with a length", "down", 0, f"200 {HUGE}", fixed(HUGE), response=HUGE)
case("more than 4 GiB in chunks of 16 KiB", "down", 0, f"200 {HUGE}", chunked(HUGE, 16384), response=HUGE)
case("more than 4 GiB in one chunk", "down", 0, f"200 {HUGE}", chunked(HUGE, HUGE), response=HUGE)
case("send more than 4 GiB with a length", "up", HUGE, "200 2", upload(HUGE, False), request=HUGE)
case("send more than 4 GiB in chunks", "chunks", HUGE, "200 2", upload(HUGE, True), request=HUGE)
BIG = len(CASES)
case("a small reply", "down", 0, f"200 {MIB}", fixed(MIB))
case("a small upload", "chunks", MIB, "200 2", upload(MIB, True))
case("exactly the limit with a length", "down", 0, f"200 {LIMIT}", fixed(LIMIT))
case("one byte over the limit with a length", "down", 0, "failed 0", fixed(0, LIMIT + 1))
case("exactly the limit in chunks", "down", 0, f"200 {LIMIT}", chunked(LIMIT, 65536))
case("one byte over the limit in chunks", "down", 0, "failed", chunked(LIMIT + 1, 65536))
case("exactly the limit until the end", "down", 0, f"200 {LIMIT}", until_close(LIMIT))
case("more than the limit until the end", "down", 0, "failed", until_close(LIMIT + 1))
case("exactly the limit sent", "chunks", LIMIT, "200 2", upload(LIMIT, True))
case("one byte over the limit sent with a length", "up", LIMIT + 1, "failed 0", None, silent=True)
case("one byte over the limit sent in chunks", "chunks", LIMIT + 1, "failed 0", upload(LIMIT + 1, True))
case("one byte over 16 MiB without a larger limit", "down", 0, "failed 0", fixed(0, 16 * MIB + 1), response=16 * MIB)
case("a limit of ten bytes, ten bytes", "down", 0, "200 10", fixed(10), response=10)
case("a limit of ten bytes, eleven bytes", "down", 0, "failed 0", fixed(11), response=10)
case("16 MiB kept in memory", "kept", 0, f"200 {16 * MIB}", fixed(16 * MIB), response=MOST)
case("over 16 MiB kept in memory", "kept", 0, "failed 0", fixed(0, 16 * MIB + 1), response=MOST)
case("over 16 MiB kept in memory, in chunks", "kept", 0, "failed 0", chunked(16 * MIB + 1, 65536), response=MOST)
case("over 16 MiB kept in memory, until the end", "kept", 0, "failed 0", until_close(16 * MIB + 1), response=MOST)
case("over 16 MiB sent from memory", "body", 16 * MIB + 1, "failed 0", None, request=MOST, silent=True)
case("a length over 1 PiB", "down", 0, "failed 0", fixed(0, MOST + 1), response=MOST)
case("a length that wraps to five", "down", 0, "failed 0", fixed(5, (1 << 64) + 5), response=MOST)
case("a chunk over 1 PiB", "down", 0, "failed 0", chunked(0, 1, line=b"%x\r\n" % (MOST + 1)), response=MOST)
case("a chunk that wraps to five", "down", 0, "failed 0", chunked(0, 1, line=b"10000000000000005\r\nxxxxx\r\n0\r\n\r\n"), response=MOST)
case("a limit over 1 PiB for replies", "down", 0, "failed 0", None, response=MOST + 1, silent=True)
case("a limit over 1 PiB for requests", "chunks", 1, "failed 0", None, request=MOST + 1, silent=True)
case("a length whose lowest 32 bits are five", "down", 0, "failed", fixed(5, (1 << 32) + 5, cut=True), response=MOST)
# The framing of 400,000 one-byte chunks takes 2 MB. RFC 9112 section 7.1.1 asks for a limit on extensions.
case("chunks of one byte", "down", 0, "200 400000", chunked(400_000, 1))
case("send chunks of one byte", "bytes", 250_000, "200 2", upload(250_000, True))
case("send chunks of one byte without a larger limit", "bytes", 250_000, "failed 0", upload(250_000, True), request=16 * MIB)
case("chunks of one byte without a larger limit", "down", 0, "failed", chunked(400_000, 1), response=16 * MIB)
case("chunks of one byte with 100 bytes of extension", "down", 0, "failed", chunked(40_000, 1, b";a=" + b"e" * 97))


def serve(listener, reply):
    """Play the peer until the client ends its connection. Returns the first bytes it sent."""
    sent = b""
    with listener.accept()[0] as peer:
        peer.settimeout(TIMEOUT)
        try:
            while b"\r\n\r\n" not in sent and (part := peer.recv(65536)):
                sent += part
            if reply is not None and sent:
                rest = sent.split(b"\r\n\r\n", 1)[1]
                reply(peer, rest) if hasattr(reply, "reads") else reply(peer)
                while peer.recv(65536):
                    pass
        except ConnectionError:
            pass  # It refused the rest.
    return sent


def attempt(command, row):
    """What was wrong, or nothing, and the client's peak memory."""
    name, order, size, request, response, reply, answer, silent = row
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(10)
        port = listener.getsockname()[1]
        with subprocess.Popen([*command, str(port), order, str(size), str(request), str(response)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            try:
                sent = b"" if silent else serve(listener, reply)
                said = process.stdout.readline().decode().strip()
                peak = re.search(r"VmHWM:\s+(\d+)", Path(f"/proc/{process.pid}/status").read_text())
                peak = int(peak[1]) << 10 if peak else 0
                process.stdin.close()
                process.wait(10)
                if silent:
                    listener.settimeout(0)
                    try:
                        sent = serve(listener, None)
                    except BlockingIOError:
                        pass  # A pool does not connect for a request it refuses.
            except TimeoutError:
                return f"{name}: no connection, or it stayed open", 0
            finally:
                process.kill()
    if silent and sent:
        return f"{name}: sent {sent[:60]!r}", peak
    state, count = (said.split() + ["", "0"])[:2]
    good = said == answer or answer == "failed" == state and int(count) <= response
    return "" if good else f"{name}: said {said!r}, not {answer!r}", peak


def failures(command, cases=None, workers=4):
    cases = CASES if cases is None else cases
    big = [row for row in cases if row in CASES[:BIG]]
    with ThreadPoolExecutor(workers) as pool:
        small = list(pool.map(lambda row: attempt(command, row), [row for row in cases if row not in big]))
    found = [problem for problem, _ in small if problem]
    if big:
        # Few copies are quick enough only alone. Two leave room for both ends.
        usual = max(attempt(command, row)[1] for row in CASES[BIG:BIG + 2])
        with ThreadPoolExecutor(2) as pool:
            for row, (problem, peak) in zip(big, pool.map(lambda row: attempt(command, row), big)):
                found += [problem] if problem else []
                if peak > usual + SPARE:
                    found.append(f"{row[0]}: took {peak >> 20} MiB, a small one {usual >> 20} MiB")
    return found


def engines(name, command):
    yield name, [*command, "--large"]
    if name != "csharp":  # The C# pool uses its one client.
        yield f"{name}, without waiting threads", [*command, "--async", "--large"]


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    failed = False
    # "rust" is a rustc build of the Rattle checks. It carries no native verdict.
    commands = dict(STREAMING, rust=[os.environ.get("RUST_CHECKS", "")])
    for language in sys.argv[1:] or ["csharp", "blood", "rattle"]:
        for name, command in engines(language, commands[language]):
            found = failures(command)
            failed |= bool(found)
            print(name, *found, sep="\n  ") if found else print(name, len(CASES), "cases passed, five of them with more than 4 GiB", flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
