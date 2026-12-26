"""Serve the same generated response bytes to the C#, Blood and Rattle clients and compare what each reports.

The three share one decision table, so any difference between them is a bug.
Every eighth input is also sent in pieces, and each client must read it the same way.
Run `python -m tests.fuzz.responses --seed 1 --cases 1500`.
A difference prints the smallest input found that still shows it."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
import random
import re
import select
import socket
import subprocess
import sys
import time

from tests.fuzz.differential import WILD, chunks, mutate, pick
from tests.library.client_reuse import hold

# The public client examples. Each connects to the port it is given, sends the
# methods in order on that one connection and prints, for every reply it
# accepts, the fields, the trailers, the status, the body length and the body.
CLIENTS = {
    "csharp": ["dotnet", "examples/client/csharp/bin/Release/net11.0/ClientExample.dll"],
    "blood": [os.environ.get("BLOOD_CLIENT", "examples/client/blood/client")],
    "rattle": [os.environ.get("RATTLE_CLIENT", "src/rattle/bazel-bin/client_example")],
}
# How long the peer waits for a client to act on a response before it closes its
# side. A client that asks again after that close was only slow. That input is
# served again with five times the wait, so the wait does not decide a result.
WAIT = 0.3
# A client that has not left after this long is stopped. A busy machine can hold
# a process up that long, so the input is served again with five times the time.
HUNG = 12
# A long run of one character in a printed difference.
LONG = re.compile(r"(\w)\1{60,}")
RECORD = re.compile(rb"(\d+) (\d+)\n")


def interim(rng):
    return pick(rng, [b"HTTP/1.1 100 Continue\r\n\r\n", b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n", b"HTTP/1.1 102 Processing\r\n\r\n"],
                [b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: x\r\nConnection: upgrade\r\n\r\n", b"HTTP/1.1 100 Continue\r\nContent-Length: 1\r\n\r\nx",
                 b"HTTP/1.1 100 Continue\r\nContent-Length: 0\r\n\r\n", b"HTTP/1.1 100 Continue\r\nTransfer-Encoding: chunked\r\n\r\n",
                 b"HTTP/1.1 103 Early Hints\r\nConnection: close\r\n\r\n", b"HTTP/1.0 100 Continue\r\n\r\n", b"HTTP/1.1 100\r\n\r\n", b"HTTP/1.1 199 x\r\n\r\n",
                 b"HTTP/1.1 100 Continue\r\n\r\n" * 16, b"HTTP/1.1 100 Continue\r\n\r\n" * 17, b"HTTP/1.1 103 Early Hints\r\nX-A: \x80\r\n\r\n",
                 b"HTTP/1.1 100 Continue\r\n", b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\nLink: </b>\r\n\r\n"], 0.2)


def response(rng, method):
    """One final response from the grammar, mostly valid. Returns its bytes and whether it ends when the connection closes."""
    WILD[0] = rng.choice([1.0, 0.3, 0.1])
    version = pick(rng, [b"HTTP/1.1"], [b"HTTP/1.0", b"HTTP/1.2", b"HTTP/2.0", b"http/1.1", b"HTTP/1.1 ", b"HTTP/01.1", b"HTTP/1.10", b"HTTP/0.9", b"HTTP/1", b"ICY", b""], 0.08)
    status = pick(rng, [b"200", b"200", b"200", b"200", b"404", b"500", b"204", b"304", b"205", b"206", b"301"],
                  [b"099", b"100", b"101", b"199", b"600", b"999", b"1000", b"20", b"2xx", b"0200", b"+200", b"200 200", b" 200", b"-200", b"2 0", b""], 0.08)
    reason = pick(rng, [b" OK", b" Not Found", b" "], [b"", b" \x80", b" a\tb", b"  ", b" \0", b"\tOK", b" " + b"r" * 9000, b" OK ", b" a\rb"], 0.08)
    body = bytes(rng.choice(b"abcdefghij0123456789") for _ in range(pick(rng, [0, 1, 3, 5, 10, 16, 40], [9000, 70000], 0.03)))
    empty = method == "HEAD" or status in (b"204", b"304")
    framing = pick(rng, ["none", "length", "length", "chunked", "chunked"], ["both", "two lengths", "two lengths", "two codings"], 0.2)
    if status in (b"204", b"304", b"205"):
        # 204 carries no framing field. 304 may repeat the length of the selected content. 205 has no content.
        framing = pick(rng, ["none"] if status == b"204" else ["none", "length"] if status == b"304" else ["zero", "zero", "none"], ["length", "chunked", "zero"], 0.2)
    lines = []
    length = pick(rng, [b"%d"], [b"%d ", b" %d", b"+%d", b"0%d", b"%d,%d", b"%d, %d", b"0x%d", b"%d\t", b"-%d", b"%d.0", b"%de0", b"%d;", b'"%d"', b"%d,", b",%d"], 0.12)
    length = length % ((0 if framing == "zero" else len(body),) * length.count(b"%d"))
    coding = pick(rng, [b"chunked"], [b"Chunked", b"CHUNKED", b"gzip, chunked", b"chunked, gzip", b"identity", b"chunked, chunked", b" chunked", b"gzip",
                                      b"chunked ", b"chunked;q=1", b"\tchunked", b",chunked", b"chunked,", b"chunked ,", b", chunked", b"chunked,,", b"x", b"", b"chunke", b"chunkedd"], 0.2)
    wire = body
    if framing in ("length", "both", "two lengths", "zero"):
        lines.append(pick(rng, [b"Content-Length: "], [b"content-length: ", b"Content-Length:", b"Content-Length : ", b"Content_Length: ",
                                                       b"Content-Length:\t", b"Content-Length: \r\n "], 0.08) + length)
    if framing == "two lengths":
        lines.append(b"Content-Length: " + pick(rng, [b"%d" % len(body)], [b"%d" % (len(body) + 1), b"0", b"", b"0%d" % len(body)], 0.5))
    if framing in ("chunked", "both", "two codings"):
        lines.append(pick(rng, [b"Transfer-Encoding: "], [b"transfer-encoding: ", b"Transfer-Encoding:", b"Transfer-Encoding : ",
                                                          b"Transfer_Encoding: ", b"Transfer-Encoding: \r\n ", b"Transfer-Encoding:\x0b"], 0.08) + coding)
        wire = chunks(rng, body)
    if framing == "two codings":
        lines.append(b"Transfer-Encoding: " + pick(rng, [b"chunked"], [b"gzip", b"identity", b""], 0.5))
    if framing in ("none", "zero"):
        wire = body if framing == "none" and rng.random() < 0.8 else b""
    if empty and rng.random() < 0.9:
        # No body follows these, whatever the fields say (RFC 9112 §6.3).
        wire = b""
    for _ in range(rng.choice([0, 0, 1, 2])):
        lines.append(pick(rng, [b"Content-Type: text/plain", b"Connection: keep-alive", b"Server: x", b"Date: Fri, 25 Dec 2026 00:00:00 GMT", b"Trailer: X-T",
                                b"Set-Cookie: a=b\r\nSet-Cookie: c=d", b"Connection: close", b"X-A: b", b"Vary: a, b", b"ETag: \"a\""],
                          [b"X-A:", b"X-A: \x80", b"X-A: a\0b", b"X A: b", b": b", b"X-A", b"X-A: a\rb", b" X-A: b", b"Connection: x, close", b"Connection: Close",
                           b"Connection: keep-alive, close", b"Connection: Transfer-Encoding", b"Upgrade: x\r\nConnection: upgrade", b"X-A: " + b"a" * 8200,
                           b"X-A\x0c: b", b"X-A: b\r\n\tc", b"Content-Type: multipart/byteranges; boundary=x", b"Content-Range: bytes 0-0/1",
                           b"Content-Range: bytes 0-0/1\r\nContent-Range: bytes 0-0/1", b"Content-Encoding: gzip", b"Keep-Alive: timeout=5", b"Proxy-Connection: close",
                           b"Connection: \x80", b"Connection:", b"Connection: close\r\nConnection: keep-alive", b"\r\n".join(b"X-%d: y" % n for n in range(101)),
                           b"x-a:  b  ", b"X-A:b\t", b"X-A: b;c=\"d,e\""], 0.25))
    rng.shuffle(lines)
    end = pick(rng, [b"\r\n"], [b"\n", b"\r", b"\r\r\n", b"\n\r\n"], 0.03)
    start = pick(rng, [b""], [b"\r\n", b"\n", b"\r\n\r\n", b" "], 0.03) + version + b" " + status + reason + pick(rng, [b"\r\n"], [b"\n", b"\r"], 0.03)
    until_close = not empty and framing == "none"
    return start + b"".join(line + pick(rng, [b"\r\n"], [b"\n", b"\r"], 0.02) for line in lines if line) + end + wire, until_close


def sized(size):
    """A good response of exactly this many bytes. The clients read 8192 at a time."""
    head = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n"
    body = size - len(head % size)
    while len(head % body) + body < size:
        body += 1
    return head % body + b"z" * body


def edge(rng):
    """A good response with one thing next to a limit that the three clients share, with two wrong
    bytes where a chunk must end, or with a second response that begins where one of the clients' reads ends."""
    near = rng.randint(-2, 2)
    line = b"X-A: ".ljust(8192 + near, b"a") + b"\r\n"
    many = b"".join(b"X-%d: y\r\n" % n for n in range(100 + near))
    full = b"".join(b"X-%d: ".ljust(8000, b"a") % n + b"\r\n" for n in range(8))
    head, coded = b"HTTP/1.1 200 OK\r\n", b"Transfer-Encoding: chunked\r\n\r\n"
    # The start line counts towards a head of 64 KiB, and so do the empty line and every line end.
    big = full + b"X-B: ".ljust(65536 - len(head) - len(full) - len(b"\r\nContent-Length: 0\r\n\r\n") + near, b"b") + b"\r\n"
    if rng.random() < 0.15:
        return rng.choice([sized(8192 + near), sized(16384 + near)]) + head + b"Content-Length: 8\r\n\r\nunbidden", False
    if rng.random() < 0.15:
        return head + coded + b"1\r\nx" + rng.choice([b"xx", b"\n\n", b"\r\r", b"\n\r", b"  ", b"\r0", b"0\n", b"\0\0"]) + b"0\r\n\r\n", False
    if rng.random() < 0.1:
        return b"HTTP/1.1 " + rng.choice([b"099", b"600", b"700", b"999"]) + b" x\r\nContent-Length: 0\r\n\r\n", False
    return rng.choice([
        head + line + b"Content-Length: 0\r\n\r\n",
        head + many + b"\r\n",
        head + b"X-A:\tb\t\r\nX-B: b \t \r\nContent-Length: 0\t\r\n\r\n",
        head + b"X-C: y\r\n" * (99 + near) + b"Content-Length: 1\r\n\r\nx",
        head + big + b"Content-Length: 0\r\n\r\n",
        b"HTTP/1.1 200 ".ljust(8192 + near, b"r") + b"\r\nContent-Length: 0\r\n\r\n",
        head + coded + b"0\r\n" + many + b"\r\n",
        head + coded + b"0\r\n" + line + b"\r\n",
        head + coded + b"0\r\n" + full + b"X-B: ".ljust(65536 - len(full) - 4 + near, b"b") + b"\r\n\r\n",
        head + coded + b"1;a=".ljust(8192 + near, b"e") + b"\r\nx\r\n0\r\n\r\n",
        head + coded + b"1".rjust(8192 + near, b"0") + b"\r\nx\r\n0\r\n\r\n",
        # The framing of chunks may cost 1 MiB: this many lines of 8000 bytes, then one that ends near the limit.
        head + coded + (b"1;a=".ljust(8000, b"e") + b"\r\nx\r\n") * 130 + b"1;a=".ljust(1048576 - 130 * 8004 - 4 - 5 + near, b"e") + b"\r\nx\r\n0\r\n\r\n",
        head + coded + rng.choice([b"1000001", b"1000000", b"ffffffff", b"100000001", b"ffffffffffffffff", b"10000000000000001"]) + b"\r\nx\r\n0\r\n\r\n",
        head + b"Content-Length: " + rng.choice([b"16777217", b"4294967297", b"18446744073709551617", b"9" * 40, b"0" * 40 + b"1"]) + b"\r\n\r\nx",
        b"HTTP/1.1 304 x\r\nContent-Length: " + rng.choice([b"16777217", b"18446744073709551617", b"9" * 4000]) + b"\r\n\r\n",
        head + b"Connection: " + b"," * (15 + near) + b"\r\nContent-Length: 0\r\n\r\n",
        head + b"Connection: ,\r\n" * (15 + near) + b"Connection: close\r\nContent-Length: 0\r\n\r\n",
        head + b"Transfer-Encoding: chunked" + b"," * (15 + near) + b"\r\n\r\n0\r\n\r\n",
        b"HTTP/1.1 100 Continue\r\n\r\n" * (16 + near) + head + b"Content-Length: 0\r\n\r\n",
        head + coded + b"0\r\n" + rng.choice([b"Host", b"Content-Length", b"Transfer-Encoding", b"Connection", b"TE", b"Trailer", b"Upgrade", b"Expect", b"Authorization",
                                              b"Proxy-Authorization", b"Content-Type", b"Content-Encoding", b"Content-Range", b"Set-Cookie", b"Range", b"If-Match",
                                              b"Date", b"Location", b"Cache-Control", b"Vary", b"Retry-After", b"Age", b"Keep-Alive", b"ETag"]) + b": 1\r\n\r\n",
    ]), False


def exchange(rng, method):
    data, until_close = edge(rng) if rng.random() < 0.1 else response(rng, method)
    return b"".join(interim(rng) for _ in range(rng.choice([0, 0, 0, 0, 0, 1, 1, 2]))) + data, until_close


def case(rng):
    """What the peer writes after the first request, what it writes after a second one if the client sends it,
    and whether it closes its side at once after the first."""
    methods = [rng.choice(["GET", "GET", "GET", "HEAD"]), "GET"]
    first, until_close = exchange(rng, methods[0])
    second, kind = None, rng.random()
    if kind < 0.12:
        # A second response that no request asked for yet.
        first += exchange(rng, methods[1])[0]
    elif kind < 0.5 and not until_close:
        second = exchange(rng, methods[1])[0]
        if rng.random() < 0.3:
            second = mutate(rng, second)
    if rng.random() < 0.35:
        first = mutate(rng, first)
    if rng.random() < 0.06:
        first, second = first[:rng.randrange(len(first) + 1)], None
    return methods, first, second, second is None and (until_close or rng.random() < 0.6)


def request(peer, pending):
    """Read one request and its content. Returns None if the client closed first."""
    while True:
        head, gap, rest = pending.partition(b"\r\n\r\n")
        if gap:
            size = re.search(rb"(?i)\r\ncontent-length: (\d+)", head)
            if len(rest) >= (int(size[1]) if size else 0):
                return head
        try:
            more = peer.recv(65536)
        except OSError:
            return None
        if not more:
            return None
        pending += more


def serve(command, methods, first, second, close, cuts=(), wait=WAIT, hung=HUNG):
    """Run one client against one scripted peer on its own loopback port.

    Returns what the client printed, whether a second request arrived, the exit code,
    and whether the peer closed its side only because the client stayed silent."""
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    client = subprocess.Popen([*command, str(port), "sections", *methods], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out, asked, forced, sent, served, peer = b"", False, False, False, False, None
    limit = time.time() + hung
    try:
        ready = select.select([listener, client.stdout], [], [], hung)[0]
        if listener in ready:
            peer = listener.accept()[0]
            peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            peer.settimeout(hung)
            if request(peer, bytearray()) is not None:
                served = True
                try:
                    at = 0
                    for cut in [*cuts, len(first)]:
                        if cut == len(first):
                            # The end of the stream must arrive with the last byte. A client looks for
                            # it before it sends again, and would see one that comes later only sometimes.
                            hold(peer, 1)
                        peer.sendall(first[at:cut])
                        at = cut
                        if cut < len(first):
                            time.sleep(0.003)
                    if close:
                        peer.shutdown(socket.SHUT_WR)
                        sent = True
                    hold(peer, 0)
                except OSError:
                    sent = True
        watch, pending = [client.stdout] + ([peer] if peer else []), bytearray()
        while time.time() < limit:
            ready = select.select(watch, [], [], max(0, min(wait, limit - time.time())) if not sent else max(0, limit - time.time()))[0]
            if not ready and not sent:
                # The client neither answered nor asked again. It may be waiting for the end of the connection.
                forced = sent = True
                try:
                    peer.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
            if client.stdout in ready:
                more = os.read(client.stdout.fileno(), 65536)
                if not more:
                    break
                out += more
            if peer in ready:
                try:
                    more = peer.recv(65536)
                except OSError:
                    more = b""
                pending += more
                if not more:
                    watch.remove(peer)
                elif not asked and b"\r\n\r\n" in pending:
                    asked = True
                    try:
                        if not sent:
                            peer.sendall(second or b"")
                            peer.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    sent = True
        else:
            client.kill()
            client.wait()
            stage = "it never connected" if not peer else "it had the response" if served else "it sent no request"
            return out, asked, f"no exit in {hung} s, {stage}", forced
        code = client.wait()
        if peer in watch and not asked:
            # The client may have asked again just before it left.
            peer.setblocking(False)
            try:
                while more := peer.recv(65536):
                    pending += more
            except OSError:
                pass
            asked = b"\r\n\r\n" in pending
        return out, asked, code, forced
    finally:
        if client.poll() is None:
            client.kill()
            client.wait()
        client.stdout.close()
        listener.close()
        if peer:
            peer.close()


def block(out, at):
    """One printed field section: lines up to an empty one."""
    lines = []
    while (end := out.find(b"\r\n", at)) >= 0:
        if end == at:
            return lines, at + 2
        lines.append(out[at:end])
        at = end + 2
    return None, at


def records(out):
    """Split what a client printed into (fields, trailers, status, body) for each reply, and say whether that used every byte."""
    found, at = [], 0
    while at < len(out):
        fields, after = block(out, at)
        trailers, after = block(out, after)
        line = RECORD.match(out, after)
        if fields is None or trailers is None or not line or line.end() + int(line[2]) > len(out):
            return found, False
        at = line.end() + int(line[2])
        found.append((fields, trailers, int(line[1]), out[line.end():at]))
    return found, True


def differs(seen):
    return len({(out, asked, code) for out, asked, code, _ in seen.values()}) > 1


def shrink(data, still, budget=120):
    """Remove bytes while `still` holds."""
    size = max(1, len(data) // 2)
    while size and budget > 0:
        at, changed = 0, False
        while at < len(data) and budget > 0:
            trial = data[:at] + data[at + size:]
            budget -= 1
            if still(trial):
                data, changed = trial, True
            else:
                at += size
        if not changed or size == 1:
            size //= 2
    return data


class Peers:
    """Runs each client against its own peer, several at a time."""

    def __init__(self, names, jobs=3):
        self.names = names
        self.pool = ThreadPoolExecutor(len(names) * jobs)
        self.slow = 0

    def one(self, name, methods, first, second, close, cuts=()):
        seen = serve(CLIENTS[name], methods, first, second, close, cuts)
        if seen[3] and seen[1] or isinstance(seen[2], str):
            self.slow += 1
            seen = serve(CLIENTS[name], methods, first, second, close, cuts, WAIT * 5, HUNG * 5)
        return seen

    def start(self, methods, first, second, close, cuts=()):
        return {name: self.pool.submit(self.one, name, methods, first, second, close, cuts) for name in self.names}

    def ask(self, methods, first, second, close, cuts=()):
        return {name: job.result() for name, job in self.start(methods, first, second, close, cuts).items()}


def show(seen):
    return "\n".join(f"  {name}: printed {out[:300]!r}, {'asked again' if asked else 'did not ask again'}, exit {code}" for name, (out, asked, code, _) in seen.items())


def check(peers, number, methods, first, second, close, cuts, seen, pieces, tally, failures):
    if differs(seen) and differs(peers.ask(methods, first, second, close)):
        small = shrink(first, lambda trial: differs(peers.ask(methods, trial, second, close)))
        if second:
            second = shrink(second, lambda trial: differs(peers.ask(methods, small, trial, close)), 40)
        failures.append(f"case {number}: the clients disagree after {' then '.join(methods)} on {small!r}"
                        + (f" then {second!r}" if second is not None else "") + (", closed at once" if close else "") + "\n" + show(peers.ask(methods, small, second, close)))
        return
    out, asked, code, _ = next(iter(seen.values()))
    replies, clean = records(out)
    if not clean or code not in (0, 1):
        failures.append(f"case {number}: the clients agree on something that is not a list of replies, after {methods[0]} on {first!r}\n" + show(seen))
        return
    tally["accepted" if replies else "refused"] += 1
    tally["again"] += asked
    tally["two"] += len(replies) > 1
    for name in pieces:
        # The same bytes in pieces must give the same first reply.
        if records(pieces[name][0])[0][:1] != records(seen[name][0])[0][:1]:
            whole = serve(CLIENTS[name], methods[:1], first, None, True)
            again = serve(CLIENTS[name], methods[:1], first, None, True, cuts)
            if records(again[0])[0] != records(whole[0])[0]:
                failures.append(f"case {number}: {name} reports differently when {first!r} arrives cut at {cuts}\n  whole:  {whole[0][:300]!r}\n  pieces: {again[0][:300]!r}")


def run(names, seed, cases, jobs=3, stop=5):
    rng = random.Random(seed)
    failures = []
    tally = {"accepted": 0, "refused": 0, "again": 0, "two": 0, "split": 0}
    peers = Peers(names, jobs)
    try:
        for start in range(0, cases, jobs):
            group = []
            for number in range(start, min(cases, start + jobs)):
                methods, first, second, close = case(rng)
                cuts = None
                if number % 8 == 0 and len(first) > 1:
                    cuts = sorted(rng.sample(range(1, len(first)), min(len(first) - 1, rng.choice([1, 2, 4]))))
                    tally["split"] += 1
                group.append((number, methods, first, second, close, cuts, peers.start(methods, first, second, close),
                              peers.start(methods[:1], first, None, True, cuts) if cuts else {}))
            for number, methods, first, second, close, cuts, whole, pieces in group:
                seen, pieces = ({name: job.result() for name, job in jobs.items()} for jobs in (whole, pieces))
                if len(failures) < stop:
                    check(peers, number, methods, first, second, close, cuts, seen, pieces, tally, failures)
            if len(failures) >= stop:
                break
    finally:
        peers.pool.shutdown()
    failures = [LONG.sub(lambda run: f"{run[1]}<{len(run[0])} times {run[1]}>", failure) for failure in failures]
    tally["slow"] = peers.slow
    return failures, tally


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("clients", nargs="*", default=list(CLIENTS))
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--cases", type=int, default=1500)
    parser.add_argument("--jobs", type=int, default=3, help="inputs served at the same time")
    options = parser.parse_args()
    began = time.time()
    failures, tally = run(options.clients, options.seed, options.cases, options.jobs)
    print("\n".join(failures))
    print(f"seed {options.seed}: {options.cases} inputs to {', '.join(options.clients)} in {time.time() - began:.0f} s. "
          f"{tally['accepted']} first responses were taken and {tally['refused']} refused. {tally['again']} times the client asked again on the same connection, "
          f"{tally['two']} times it took a second response. {tally['split']} were also sent in pieces. "
          f"{tally['slow']} inputs were served again with a longer wait.")
    if failures:
        sys.exit(f"{len(failures)} differences")
