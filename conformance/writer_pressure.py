"""Check an ordinary fixed-length response producer against a slow Linux peer."""
import argparse
import json
from pathlib import Path
import socket
import subprocess
import time

if __package__:
    from .run import HOST, TIMEOUT, child, equal, fetch, read_exact, reply
else:
    from run import HOST, TIMEOUT, child, equal, fetch, read_exact, reply

LENGTH = 16 << 20
WINDOW = 32 << 10
WORKERS = 2
BUDGET = 32 << 20
WRITE_SECONDS = 2
EARLY = .050
LATE = .35
PROBE_SECONDS = 1
POLL_SECONDS = .010
BLOCK = 65536
PERIOD = 251
PATTERN = bytes(range(PERIOD)) * (BLOCK // PERIOD + 2)
ESTABLISHED, FIN_WAIT1 = "01", "04"


def tcp(state, ports):
    server, client = (f"0100007F:{p:04X}" for p in ports)
    hits = [s for line in state.splitlines()[1:]
            if (s := line.split())[1:3] == [server, client]]
    if not hits:
        return None, 0
    if len(hits) != 1:
        raise ValueError("ambiguous server socket")
    return hits[0][3], int(hits[0][4].split(":")[0], 16)


def sample(ports):
    return tcp(Path("/proc/net/tcp").read_text(), ports)


def queued(ports):
    state, count = sample(ports)
    if state != ESTABLISHED or count == 0:
        raise ValueError("expected an established writer with queued bytes")
    return count


def expire(ports, sent, head):
    # Bracket the transition. A delayed observer that skips the lower
    # bound cannot tell a premature FIN from a timely one. A server may also
    # reset the connection. Then its end is gone from the table at once.
    lower = sent + WRITE_SECONDS - EARLY
    upper = head + WRITE_SECONDS * (1 + LATE)
    last_open = None
    while time.monotonic() < upper:
        before = time.monotonic()
        state, count = sample(ports)
        after = time.monotonic()
        if state is None or state == FIN_WAIT1 and count:
            if last_open is None or last_open < lower or after > upper:
                raise ValueError("early end or unconfirmed deadline window")
            return last_open - sent, after - head, state is None
        if state != ESTABLISHED or not count:
            raise ValueError("lost queued writer before expiry")
        last_open = before
        time.sleep(POLL_SECONDS)
    raise TimeoutError("no FIN or reset within the write budget and scheduling allowance")


def body(reader):
    # Compare the exact prefix, including a short last read. RFC 9112
    # §§6.3 and 8 forbid treating the next response as missing content.
    offset = 0
    while offset < LENGTH:
        data = read_exact(reader, min(BLOCK, LENGTH - offset))
        if not data:
            break
        begin = offset % PERIOD
        if data != PATTERN[begin:begin + len(data)]:
            raise ValueError(f"unexpected body or successor in block at {offset}")
        offset += len(data)
    equal(offset, LENGTH, "resumed bytes")
    return offset


def cut(reader, reset):
    """The prefix of an expired reply. Only a connection seen to be reset may end in an error."""
    offset = 0
    try:
        while data := reader.read(BLOCK):
            begin = offset % PERIOD
            if data != PATTERN[begin:begin + len(data)]:
                raise ValueError(f"unexpected body or successor in block at {offset}")
            offset += len(data)
        ended = False
    except ConnectionResetError:
        ended = True
    equal(ended, reset, "a reset seen by the client")
    if not 0 < offset < LENGTH:
        raise ValueError("expiry needs a nonempty proper prefix")
    return offset


def marker(reader, value):
    reply(reader, {"status": 200, "length": len(value)}, value)


def probe(address, value):
    start = time.monotonic()
    with socket.create_connection(address, PROBE_SECONDS) as peer, peer.makefile("rb") as reader:
        peer.sendall(fetch(b"/mark" + value, close=True))
        marker(reader, value)
        equal(reader.read(1), b"", "extra probe bytes")
    elapsed = time.monotonic() - start
    if elapsed > PROBE_SECONDS:
        raise TimeoutError("independent GET exceeded one second")
    return elapsed


def trial(address, expires):
    events = []
    result = dict(mode="expire" if expires else "resume", events=events)
    with socket.socket() as peer, peer.makefile("rb", buffering=0) as reader:
        peer.settimeout(TIMEOUT)
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, WINDOW)
        peer.connect(address)
        ports = address[1], peer.getsockname()[1]
        sent = time.monotonic()
        peer.sendall(fetch(b"/bytes/%d" % LENGTH) + fetch(b"/mark?next", close=True))
        reply(reader, {"status": 200, "length": LENGTH}, b"")
        head = time.monotonic()
        # Allow the receive window to fill without consuming the body.
        time.sleep(.100)
        result["before"] = queued(ports)
        events.append("queued")
        result["independent_ms"] = round(1000 * probe(address, b"?other"), 3)
        events.append("independent")
        result["after"] = queued(ports)
        events.append("pending")
        if expires:
            low, high, reset = expire(ports, sent, head)
            result.update(open_from_send_ms=round(1000 * low, 3), fin_from_head_ms=round(1000 * high, 3), reset=reset)
            events.append("expire")
        else:
            events.append("resume")
        if expires:
            result["bytes"] = cut(reader, reset)
            events.append("prefix")
        else:
            result["bytes"] = body(reader)
            events.append("whole")
            marker(reader, b"?next")
            events.append("successor")
            equal(reader.read(1), b"", "unexpected bytes after response")
        events.append("eof")
    result["recovery_ms"] = round(1000 * probe(address, b"?after"), 3)
    events.append("recovered")
    return result


def check(command):
    with socket.socket() as reserve:
        reserve.bind((HOST, 0))
        address = reserve.getsockname()
    args = command + list(map(str, (address[1], WORKERS, BUDGET)))
    with child(args, address[1], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        until = time.monotonic() + TIMEOUT
        while True:
            try:
                probe(address, b"?ready")
                break
            except ConnectionRefusedError:
                if proc.poll() is not None or time.monotonic() >= until:
                    raise
                time.sleep(POLL_SECONDS)
        records = [trial(address, expires) for expires in (False, True)]
        output, _ = proc.communicate(timeout=TIMEOUT)
        equal(proc.returncode, 0, "adapter exit")
        equal(output, b"stopped\n", "expected a clean drain")
        for row in records:
            row["events"].append("stopped")
        return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    for record in check(parser.parse_args().command):
        print(json.dumps(record))
