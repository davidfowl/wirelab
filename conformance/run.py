"""Standalone HTTP/1.1 loopback profiles. Standard library only."""
import argparse
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import time

HOST = "127.0.0.1"
TIMEOUT = 8
CLIENTS = ("client", "client-api", "duplex", "expect", "eof")
PROFILES = ("server", "storage", "stream", "admission", "pressure", "shutdown", *CLIENTS)
CASES = Path(__file__).with_name("cases.json")


def wire(text):
    return text.encode("latin1")


def equal(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label} expected {expected!r}, got {actual!r}")


def line(reader):
    value = reader.readline(8194)
    if not value.endswith(b"\r\n") or b"\r" in value[:-2]:
        raise ValueError(f"expected CRLF line, got {value[:100]!r}")
    return value[:-2]


def fields(reader):
    result = {}
    for _ in range(101):
        raw = line(reader)
        if not raw:
            return result
        key, sep, value = raw.partition(b":")
        if not sep or not key or key.strip() != key:
            raise ValueError(f"bad field {raw[:100]!r}")
        result.setdefault(key.lower(), []).append(value.strip(b" \t"))
    raise ValueError("too many fields for this profile")


def read_exact(reader, size):
    # Unbuffered sockets can return a short read without reaching EOF.
    first = reader.read(size)
    if len(first) == size or not first:
        return first
    result = bytearray(first)
    while len(result) < size:
        part = reader.read(size - len(result))
        if not part:
            break
        result.extend(part)
    return bytes(result)


def reply(reader, expected, data=None):
    status = line(reader)
    prefix = b"HTTP/1.1 %d " % expected["status"]
    equal(status[:len(prefix)], prefix, "status")
    head = fields(reader)
    if expected["status"] == 100:
        for forbidden in (b"content-length", b"transfer-encoding"):
            equal(head.get(forbidden), None, "framing on interim response")
        return
    choices = ("length" in expected, "coding" in expected, expected.get("unframed") is True)
    if sum(choices) != 1:
        raise ValueError("expected exactly one framing decision")
    length = [wire(str(expected["length"]))] if "length" in expected else []
    coding = [wire(expected["coding"])] if "coding" in expected else []
    equal(head.get(b"content-length", []), length, "length")
    equal([v.lower() for v in head.get(b"transfer-encoding", [])], coding, "coding")
    for name in expected.get("absent", []):
        equal(head.get(wire(name.lower())), None, name)
    for name, value in expected.get("fields", {}).items():
        values = head.get(wire(name.lower()), [])
        if name.lower() == "connection":
            values = [v.lower() for v in values]
            value = value.lower()
        equal(values, [wire(value)], name)
    if data is None:
        data = wire(expected["data"])
    actual = read_exact(reader, len(data))
    if actual != data:
        mismatch = next((i for i, (a, b) in enumerate(zip(actual, data)) if a != b), len(actual))
        raise ValueError(f"wire data differs at offset {mismatch}, received {len(actual)} of {len(data)} bytes")
    return head


@contextmanager
def child(command, port, **kwargs):
    proc = subprocess.Popen(command, env=dict(os.environ, HTTP11_PORT=str(port)), **kwargs)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if proc.stdout:
            proc.stdout.close()


@contextmanager
def endpoint(command, port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, port))
        address = sock.getsockname()
    # The port goes last unless the command says where.
    port = str(address[1])
    placed = [port if arg == "{port}" else arg for arg in command]
    with child(placed if placed != command else command + [port], address[1], stdout=sys.stderr) as proc:
        deadline = time.monotonic() + TIMEOUT
        while True:
            if proc.poll() is not None:
                raise RuntimeError(f"server exited with {proc.returncode}")
            try:
                with socket.create_connection(address, TIMEOUT):
                    break
            except ConnectionRefusedError:
                if time.monotonic() > deadline:
                    raise TimeoutError("server startup")
                time.sleep(0.05)
        yield address


def request_lines(case):
    suffix = wire(case["fields"] + case["next"])
    for key, expected in (("valid", case["expect"]), ("invalid", [case["reject"]])):
        for index, text in enumerate(case[key]):
            start = wire(text) + b"\r\n"
            for cut in range(len(start) + 1):
                label = f"{key} line {index}, split at byte {cut}"
                yield label, start[:cut], start[cut:] + suffix, expected


def server_exchanges(case):
    """Yield (label, writes, end input, expected replies) for one connection each.

    A comparison can replay these schedules and keep going after a difference.
    Each expected reply is a pair of the vector and its body, None for the
    vector's own data.
    """
    if case["id"] == "server.request-line":
        for label, prefix, suffix, expected in request_lines(case):
            yield label, (prefix, suffix), False, [(message, None) for message in expected]
        return
    head, body = wire(case["head"]), wire(case["body"])
    for incomplete in (False, True):
        if incomplete and "eofBeforeEnd" not in case:
            continue
        for cut in range(len(body) + (not incomplete)):
            if incomplete:
                yield f"EOF at body byte {cut}", (head + body[:cut],), True, [(case["eofBeforeEnd"], None)]
            else:
                yield (f"split at body byte {cut}", (head + body[:cut], body[cut:] + wire(case["next"])), False,
                       [(message, None) for message in case["expect"]])


def storage_exchanges(case):
    # Distinguish adjacent 8 KiB blocks, including their first and last bytes.
    for n in case["sizes"]:
        if not 2 <= n <= 16 * 1024 * 1024:
            raise ValueError(f"invalid storage test size {n}")
        data = bytes((127 * i + i // 8192) % 256 for i in range(n))
        head = wire(case["head"])
        for chunked in (False, True):
            # Keep chunk boundaries independent of buffer sizes.
            split = n // 3 + 1
            if chunked:
                start = head + b"Transfer-Encoding: chunked\r\n\r\n"
                start += b"%x\r\n" % split + data[:split] + b"\r\n%x\r\n" % (n - split)
                start += data[split:-1]
                end = data[-1:] + b"\r\n0\r\n\r\n"
            else:
                start = head + b"Content-Length: %d\r\n\r\n" % n + data[:-1]
                end = data[-1:]
            for incomplete in (False, True):
                label = f"size={n} chunked={chunked} incomplete={incomplete}"
                if incomplete:
                    yield label, (start,), True, [(case["eofBeforeEnd"], None)]
                else:
                    yield (label, (start, end + wire(case["next"])), False,
                           [({"status": 200, "length": n}, data), (case["successor"], None)])


def replay_exchanges(exchanges, address):
    for label, writes, end_input, expected in exchanges:
        try:
            with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
                for part in writes:
                    peer.sendall(part)
                if end_input:
                    peer.shutdown(socket.SHUT_WR)
                for message, data in expected:
                    reply(reader, message, data)
                equal(reader.read(1), b"", "EOF")
        except Exception as exc:
            raise ValueError(f"{label}: {exc}") from exc
        yield label


def server(case, address):
    yield from replay_exchanges(server_exchanges(case), address)


def storage(case, address):
    yield from replay_exchanges(storage_exchanges(case), address)


def fetch(key, close=False):
    return (b"GET " + key + b" HTTP/1.1\r\nHost: example.org\r\n"
            + (b"Connection: close\r\n" if close else b"") + b"\r\n")


def seed(address, key, data):
    head = (b"PUT " + key + b" HTTP/1.1\r\nHost: example.org\r\nConnection: close\r\n"
            + b"Content-Length: %d\r\n\r\n" % len(data))
    with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(head + data)
        equal(line(reader)[:13], b"HTTP/1.1 201 ", "create resource")
        headers = fields(reader)
        if headers.get(b"transfer-encoding") == [b"chunked"]:
            equal(headers.get(b"content-length"), None, "conflicting length")
            equal(reader.read(5), b"0\r\n\r\n", "empty PUT response")
        else:
            equal(headers.get(b"transfer-encoding"), None, "PUT coding")
            equal(headers.get(b"content-length"), [b"0"], "PUT length")
        equal(reader.read(1), b"", "PUT EOF")


def resources(case, address):
    size, count = case["size"], case["pairs"]
    if not 8192 <= size <= 1048576 or not 1 <= count <= 32:
        raise ValueError("invalid pressure dimensions")
    # A prime period exposes shifts by common buffer sizes.
    block = bytes(range(251))
    data = (block * (size // len(block) + 1))[:size]
    small = wire(case["marker"])
    seed(address, b"/large", data)
    seed(address, b"/small", small)
    return data, small


def fixed(reader, data):
    return reply(reader, {"status": 200, "length": len(data)}, data)


def quick(peer, reader, small, close=False):
    peer.sendall(fetch(b"/small", close))
    fixed(reader, small)
    if close:
        equal(reader.read(1), b"", "probe EOF")


def finish_pipeline(reader, large, small, count):
    # The head and first body octet were consumed before the other client ran.
    if reader.read(len(large) - 1) != large[1:]:
        raise ValueError("incorrect first response suffix")
    fixed(reader, small)
    for _ in range(count-1):
        fixed(reader, large)
        fixed(reader, small)
    equal(reader.read(1), b"", "pipeline EOF")


@contextmanager
def paused(address, large, small, count, *, drain):
    with socket.socket() as slow:
        slow.settimeout(TIMEOUT)
        # Set the receive window before the handshake. TCP may buffer ahead.
        slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
        slow.connect(address)
        with slow.makefile("rb") as reader:
            pair = fetch(b"/large") + fetch(b"/small")
            slow.sendall(pair * (count-1) + fetch(b"/large") + fetch(b"/small", True))
            reply(reader, {"status": 200, "length": len(large)}, large[:1])
            yield slow
            if drain:
                finish_pipeline(reader, large, small, count)


# Enough of a request to begin one, shared by both forms of fetch().
HELD = len(b"GET ")


def hold(pair):
    """Keep a slot by starting the next request. A server may close an idle
    connection for a waiting client, so staying connected is not enough."""
    pair[0].sendall(fetch(b"/small")[:HELD])


def finish(pair, small, *, close=False):
    peer, reader = pair
    peer.sendall(fetch(b"/small", close)[HELD:])
    fixed(reader, small)
    if close:
        equal(reader.read(1), b"", "EOF")


def follow(pair, small, live, queued, connect, *, started):
    """Finish one request on a full server while clients queue, then hold the slot.

    RFC 9112 section 9.6 lets the server make this its last reply. Then the
    connection must end, exactly one queued client must get the slot, and
    this client queues again. A close without that warning fails.
    """
    peer, reader = pair
    peer.sendall(fetch(b"/small")[HELD if started else 0:])
    head = fixed(reader, small)
    live.remove(pair)
    if [v.lower() for v in head.get(b"connection", [])] == [b"close"]:
        if not queued:
            raise ValueError("closed a connection with nobody waiting")
        equal(reader.read(1), b"", "EOF after the last reply")
        peer.close()
        peer = waiting(queued, TIMEOUT, 1)
        pair = peer, queued.pop(peer)
        fixed(pair[1], small)
        again, input = connect()
        again.sendall(fetch(b"/small"))
        queued[again] = input
    hold(pair)
    live.insert(0, pair)


def waiting(peers, seconds, expected):
    # These peers have each sent one request. No reader has prefetched input.
    ready, _, _ = select.select(list(peers), [], [], seconds)
    equal(len(ready), expected, "readable queued connections")
    if ready:
        return ready[0]


@contextmanager
def pressure_queue(case, address, large, small, drains):
    """Hold every slot and queue two replacements. Also used by the #103 timing probe."""
    with ExitStack() as owners:
        def connect():
            peer = owners.enter_context(socket.create_connection(address, TIMEOUT))
            return peer, owners.enter_context(peer.makefile("rb"))

        # Hold all other slots through the last replacement, including one
        # reusable observer. A handshake alone never establishes ownership.
        live = []
        for _ in range(case["slots"] - 2):
            pair = connect()
            quick(*pair, small)
            hold(pair)
            live.append(pair)
        stalled = []
        for drain in drains:
            stack = owners.enter_context(ExitStack())
            writer = stack.enter_context(paused(address, large, small, case["pairs"], drain=drain))
            stalled.append((stack, writer))
        queued = {}
        for _ in stalled:
            peer, reader = connect()
            peer.sendall(fetch(b"/small"))
            queued[peer] = reader
        yield live, stalled, queued, connect


def recover(case, address, large, small, first, drains):
    """Two occupied writers give up one slot at a time. No FIFO assumption."""
    quiet_time = case["quietMs"] / 1000
    with pressure_queue(case, address, large, small, drains) as (live, stalled, queued, connect):
        for index in (first, 1 - first):
            follow(live[0], small, live, queued, connect, started=True)
            waiting(queued, quiet_time, 0)
            # On resume, close() completes and checks the entire pipeline.
            # Otherwise it closes the connection with unread response bytes.
            release, _ = stalled[index]
            release.close()
            peer = waiting(queued, TIMEOUT, 1)
            reader = queued.pop(peer)
            fixed(reader, small)
            live.append((peer, reader))
            follow(live[-1], small, live, queued, connect, started=False)
        # Verify every old owner and both new ones before freeing any slot.
        for pair in live:
            finish(pair, small)
        for pair in live:
            quick(*pair, small, close=True)


def recovery_schedules(slots):
    if slots is not None and slots >= 3:
        for first in (0, 1):
            for drains in ((False, False), (True, False), (False, True), (True, True)):
                yield first, drains


def pressure(case, address):
    slots = case.get("slots")
    if slots is not None and (type(slots) is not int or not 2 <= slots <= 256):
        raise ValueError("pressure needs between 2 and 256 slots")
    large, small = resources(case, address)
    for drain in (True, False):
        label = "resume" if drain else "disconnect"
        try:
            with ExitStack() as stack:
                def connect():
                    peer = stack.enter_context(socket.create_connection(address, TIMEOUT))
                    return peer, stack.enter_context(peer.makefile("rb"))

                # Leave exactly two slots for A and B in the bounded profile.
                guards = []
                for _ in range((slots or 2) - 2):
                    guard = connect()
                    quick(*guard, small)
                    hold(guard)
                    guards.append(guard)
                with paused(address, large, small, case["pairs"], drain=drain):
                    other = connect()
                    quick(*other, small)
                    hold(other)
                    if slots is not None:
                        fresh, result = connect()
                        fresh.sendall(fetch(b"/small", True))
                        if select.select([fresh], [], [], case["quietMs"]/1000)[0]:
                            raise ValueError("fresh peer readable while all slots occupied")
                if slots is None:
                    fresh, result = connect()
                    fresh.sendall(fetch(b"/small", True))
                fixed(result, small)
                equal(result.read(1), b"", "fresh EOF")
                finish(other, small, close=True)
                for guard in guards:
                    finish(guard, small, close=True)
        except Exception as exc:
            raise ValueError(f"{label}: {exc}") from exc
        yield label

    for first, drains in recovery_schedules(slots):
        actions = ["resume" if d else "disconnect" for d in drains]
        label = f"release writer {first + 1} first, writers {actions}"
        try:
            recover(case, address, large, small, first, drains)
        except Exception as exc:
            raise ValueError(f"{label}: {exc}") from exc
        yield label


def admission_step(peer, reader, step, remaining):
    # A suspended writer owns a length and the same socket until completion
    # or EOF. Never consume bytes from another connection to finish it.
    if remaining is not None:
        if "quietMs" in step:
            if select.select([peer], [], [], step["quietMs"]/1000)[0]:
                raise ValueError("producer advanced or closed before release")
            return remaining
        if step.get("abort") is not True:
            if "finish" not in step:
                raise ValueError("expected producer completion or abort")
            data = wire(step["finish"])
            equal(len(data), remaining, "outstanding length")
            equal(read_exact(reader, len(data)), data, "producer suffix")
    else:
        if "send" not in step:
            raise ValueError("no pending producer")
        peer.sendall(wire(step["send"]))
        if step.get("endInput"):
            peer.shutdown(socket.SHUT_WR)
        expected = step["expect"]
        if "prefix" in expected:
            data = wire(expected["prefix"])
            if not 0 < len(data) < expected["length"]:
                raise ValueError("expected a proper response prefix")
            reply(reader, expected, data)
            return expected["length"] - len(data)
        reply(reader, expected)
        if expected["status"] == 100:
            return None
    equal(reader.read(1), b"", "EOF")
    return 0


def admission(case, address):
    live = {}
    with ExitStack() as stack:
        for index, step in enumerate(case["steps"], 1):
            key = step["peer"]
            try:
                if key not in live:
                    peer = stack.enter_context(socket.create_connection(address, TIMEOUT))
                    # A read-ahead buffer could hide bytes during the quiet check.
                    reader = stack.enter_context(peer.makefile("rb", buffering=0))
                    live[key] = peer, reader, None
                peer, reader, remaining = live[key]
                left = admission_step(peer, reader, step, remaining)
                if left == 0:
                    del live[key]
                    reader.close()
                    peer.close()
                else:
                    live[key] = peer, reader, left
            except Exception as exc:
                raise ValueError(f"step {index} on {key}: {exc}") from exc
        equal(list(live), [], "unfinished uploads")
    if case["steps"]:
        yield case["id"]


def observe_request(reader, port, index, method, expected):
    equal(line(reader), wire(f"{method} /{index} HTTP/1.1"), "request")
    head = fields(reader)
    equal(head.get(b"host"), [wire(f"{HOST}:{port}")], "Host")
    equal(head.get(b"transfer-encoding", []), [], "request coding")
    if expected is None:
        if head.get(b"content-length", []) not in ([], [b"0"]):
            raise ValueError("unexpected request body")
        return
    body = wire(expected["body"])
    equal(head.get(b"content-length"), [wire(str(len(body)))], "request length")
    for name, values in expected["headers"].items():
        equal(head.get(wire(name.lower())), [wire(value) for value in values], name)
    equal(reader.read(len(body)), body, "request content")


def observe_client_close(reader, case):
    # RFC 9110 §15.3.6. The positive length alone lets the client reject
    # this 205. Closing with its last byte unread can produce a TCP reset.
    # Keep this exception after all writes and before checking exit/stdout.
    try:
        extra = reader.read(1)
    except ConnectionResetError:
        if case["id"] != "client-api.nonempty-reset":
            raise
        return
    equal(extra, b"", "unexpected request after final input")


def client(case, listener, command):
    port = listener.getsockname()[1]
    command = [str(port) if arg == "{port}" else arg for arg in command]
    mode = case.get("mode", "exchange")
    for label, size in (("whole", None), ("bytewise", 1)):
        with child(command + [mode, *case["methods"]], port, stdout=subprocess.PIPE) as proc:
            with listener.accept()[0] as peer, peer.makefile("rb") as reader:
                peer.settimeout(TIMEOUT)
                for i, text in enumerate(case["responses"]):
                    observe_request(reader, port, i + 1, case["methods"][i], case.get("request"))
                    data = wire(text)
                    step = size or len(data)
                    for start in range(0, len(data), step):
                        peer.sendall(data[start:start+step])
                # A framed closing response must be sufficient before transport EOF.
                if not case.get("holdOpen"):
                    peer.shutdown(socket.SHUT_WR)
                observe_client_close(reader, case)
            stdout, _ = proc.communicate(timeout=TIMEOUT)
            equal(proc.returncode, case["exit"], "client exit")
            equal(stdout, wire(case["stdout"]), "published messages")
        yield label


def eof_observation(case, cut):
    # The vector supplies the head boundary and decoded body independently
    # of the implementation. Include the empty prefix and the full message.
    head, encoded = wire(case["head"]), wire(case["encoded"])
    end = len(head) + len(encoded)
    mode = case["boundary"]
    if mode not in ("persistent", "closing", "eof") or not 0 <= cut <= end:
        raise ValueError("invalid response boundary")
    if not head.endswith(b"\r\n\r\n"):
        raise ValueError("missing final head delimiter")
    body = wire(case["decoded"])
    if mode == "eof":
        equal(encoded, body, "close-delimited content")
        body = body[:max(0, cut - len(head))]
    complete = cut >= len(head) if mode == "eof" else cut == end
    reuse = complete and mode == "persistent"
    ready = "ready" if reuse else "closed"
    first = (wire(f"{case['status']} {len(body)} {ready}\n") + body
             if complete else b"failed closed\n")
    second = b"204 0 closed\n" if reuse else b"refused closed\n"
    return (cut < end or mode == "eof"), reuse, first + second


def eof(case, listener, command):
    port = listener.getsockname()[1]
    command = [str(port) if arg == "{port}" else arg for arg in command]
    data = wire(case["head"]) + wire(case["encoded"])
    method = case["method"]
    cuts = range(len(data) + 1)
    if "cut" in case:
        if type(case["cut"]) is not int or case["cut"] not in cuts:
            raise ValueError(f"cut must be in 0..{len(data)}")
        cuts = [case["cut"]]
    count = 2 * len(cuts)
    expected = []
    # Batched clients need a fresh connection per cut. Spool stdout to
    # avoid blocking an adapter on a full pipe during a long vector.
    with tempfile.TemporaryFile() as output, child(command + [method, str(count)], port, stdout=output) as proc:
        for style in ("whole", "bytewise"):
            for cut in cuts:
                label = f"{style} cut {cut}/{len(data)}"
                fin, reuse, result = eof_observation(case, cut)
                expected.append((label, result))
                try:
                    with listener.accept()[0] as peer, peer.makefile("rb") as reader:
                        peer.settimeout(TIMEOUT)
                        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        observe_request(reader, port, 1, method, None)
                        step = 1 if style == "bytewise" else max(1, cut)
                        for start in range(0, cut, step):
                            peer.sendall(data[start:start+step])
                        if fin:
                            peer.shutdown(socket.SHUT_WR)
                        if reuse:
                            observe_request(reader, port, 2, "GET", None)
                            peer.sendall(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")
                        equal(reader.read(1), b"", "unexpected request after final input")
                except (ValueError, OSError) as exc:
                    raise ValueError(f"{label}: {exc}") from exc
        equal(proc.wait(timeout=TIMEOUT), 0, "adapter exit")
        output.seek(0)
        for label, result in expected:
            equal(output.read(len(result)), result, label + " publication and reuse")
            yield label
        equal(output.read(1), b"", "extra client result")


def upload_bytes(reader, limit, offset=0, *, paced=False):
    # A prime period makes most shifted or repeated transport blocks visible.
    period = bytes(range(251))
    block = period * 263
    while offset < limit:
        # Pace the withholding origin so a full upload cannot race through
        # a single scheduling slice before the response reader runs.
        if paced:
            time.sleep(0.001)
        data = reader.read1(min(8192 if paced else 65536, limit - offset))
        if not data:
            break
        start = offset % len(period)
        if data != block[start:start + len(data)]:
            raise ValueError(f"wrong upload block starting at {offset}")
        offset += len(data)
    return offset


def duplex(case, listener, command):
    port = listener.getsockname()[1]
    command = [str(port) if arg == "{port}" else arg for arg in command]
    size = 8 * 1024 * 1024
    prefix = 65536
    with child(command + ["duplex", "POST"], port, stdout=subprocess.PIPE) as proc:
        with listener.accept()[0] as peer, peer.makefile("rb") as reader:
            peer.settimeout(TIMEOUT)
            equal(line(reader), b"POST /1 HTTP/1.1", "request")
            head = fields(reader)
            equal(head.get(b"host"), [wire(f"{HOST}:{port}")], "Host")
            equal(head.get(b"content-length"), [wire(str(size))], "length")
            for key in (b"transfer-encoding", b"expect", b"connection"):
                equal(head.get(key), None, "unexpected request field")
            equal(upload_bytes(reader, prefix), prefix, "upload prefix")
            peer.sendall(wire(case["before"]))
            action = case["read"]
            if action == "complete":
                equal(upload_bytes(reader, size, prefix), size, "full upload")
            elif action == "until-stop":
                # Wait for FIN before releasing the body. The sender may have
                # already queued a prefix. It must leave some content unsent.
                if upload_bytes(reader, size, prefix, paced=True) == size:
                    raise ValueError("sender finished the upload after refusal")
            elif action != "stall":
                raise ValueError("unknown origin read schedule")
            if case.get("after"):
                peer.sendall(wire(case["after"]))
            if case.get("endInput"):
                peer.shutdown(socket.SHUT_WR)
            # For stall, do not read or close the peer until the client exits.
            stdout, _ = proc.communicate(timeout=TIMEOUT)
            equal(proc.returncode, case["exit"], "client exit")
            equal(stdout, wire(case["stdout"]), "publication and reuse")
            if action == "complete":
                equal(reader.read(1), b"", "upload suffix")
        yield action


def quiet(peer, seconds):
    # This observer uses an unbuffered header reader. No prefetched content
    # can hide in makefile() while select checks the socket.
    if select.select([peer], [], [], seconds)[0]:
        first = peer.recv(1)
        if not first:
            raise ValueError("client closed during the wait")
        raise ValueError(f"premature upload starting with {first!r}")


def expect(case, listener, command):
    port = listener.getsockname()[1]
    command = [str(port) if arg == "{port}" else arg for arg in command]
    with child(command + ["expect", "POST", "/1"], port, stdout=subprocess.PIPE) as proc:
        with listener.accept()[0] as peer, peer.makefile("rb", buffering=0) as reader:
            peer.settimeout(TIMEOUT)
            equal(line(reader), b"POST /1 HTTP/1.1", "request")
            head = fields(reader)
            equal(head.get(b"host"), [wire(f"{HOST}:{port}")], "Host")
            equal(head.get(b"content-length"), [b"5"], "length")
            equal(head.get(b"expect"), [b"100-continue"], "Expect")
            equal(head.get(b"transfer-encoding"), None, "transfer coding")
            for step in case["steps"]:
                if "send" in step:
                    peer.sendall(wire(step["send"]) * step.get("repeat", 1))
                elif "quietMs" in step:
                    quiet(peer, step["quietMs"] / 1000)
                elif "body" in step:
                    for octet in wire(step["body"]):
                        equal(peer.recv(1), bytes([octet]), "released content")
                elif step == {"fin": True}:
                    equal(peer.recv(1), b"", "expected end of request input")
                elif step == {"endInput": True}:
                    peer.shutdown(socket.SHUT_WR)
                else:
                    raise ValueError(f"unknown Expect step {step}")
            equal(peer.recv(1), b"", "unexpected extra content")
            stdout, _ = proc.communicate(timeout=TIMEOUT)
            equal(proc.returncode, case["exit"], "client exit")
            equal(stdout, wire(case["stdout"]), "publication and reuse")
        yield case["id"]


def observe(profile, cases, command, port):
    if profile == "shutdown":
        from shutdown import observe_cases
        yield from observe_cases(cases, command, port or 0)
        return
    is_client = profile in CLIENTS
    port = port if port is not None else (18093 if is_client else 0)
    context = socket.create_server((HOST, port)) if is_client else endpoint(command, port)
    with context as target:
        if is_client:
            target.settimeout(TIMEOUT)
        if profile == "duplex":
            target.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
        for case in cases:
            try:
                if is_client:
                    reader = {"duplex": duplex, "expect": expect, "eof": eof}.get(profile, client)
                    runs = list(reader(case, target, command))
                else:
                    run = {"storage": storage, "admission": admission, "pressure": pressure}.get(profile, server)
                    runs = list(run(case, target))
                if not runs:
                    raise ValueError("empty schedule")
            except Exception as exc:
                yield dict(id=case["id"], passed=False, error=str(exc))
                return
            yield dict(id=case["id"], passed=True, schedules=len(runs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, help="server default ephemeral, client default 18093")
    parser.add_argument("--slots", type=int, help="check a fixed connection limit on the pressure profile")
    parser.add_argument("--case", help="run one exact case ID")
    parser.add_argument("--cut", type=int, help="replay one byte offset with --case on the eof profile")
    parser.add_argument("--vectors", type=Path, default=CASES)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    spec = json.loads(args.vectors.read_text())
    equal(spec["version"], 1, "vector version")
    cases = [c for c in spec["cases"] if c["id"].startswith(args.profile + ".")
             and (not args.case or c["id"] == args.case)]
    if not args.command or not cases or len({c["id"] for c in cases}) != len(cases):
        parser.error("provide an adapter command and select at least one unique case")
    if args.cut is not None:
        if not args.case or args.profile != "eof":
            parser.error("--cut requires --case with the eof profile")
        cases = [dict(cases[0], cut=args.cut)]
    if args.slots is not None:
        if args.profile != "pressure" or not 2 <= args.slots <= 256:
            parser.error("--slots requires pressure and a limit from 2 to 256")
        cases = [dict(c, slots=args.slots) for c in cases]
    for result in observe(args.profile, cases, args.command, args.port):
        print(json.dumps(result), flush=True)
        if not result["passed"]:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
