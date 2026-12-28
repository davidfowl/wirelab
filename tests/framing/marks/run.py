"""Send the two requests of vigil/models/framing.vigil to a real server, cut at
every place, and write what happened as marks for `vigil judge` (#352).

    python -m tests.framing.marks.run OUT.trace [server ...]

The server's reply repeats what its handler saw. A reply is the answer to
request n only if it repeats request n's method, target and body exactly.
Afterwards a third request goes on the same connection. A byte left in the
server's buffer would become the start of its method, as in "oPOST", which is a
valid name. So the method has to be compared too. The last trace of each server is a
control in which this driver swaps the two replies."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
SERVERS = {
    "csharp": ["dotnet", str(HERE / "csharp/bin/Release/net11.0/Marks.dll")],
    "blood": [str(HERE / "blood/marks")],
    "rattle": [str(ROOT / "src/rattle/bazel-bin/framing_marks")],
    "c17": [str(HERE / "c17/marks")],
}
SENT = [(b"/a", b"hello"), (b"/b", b"second body")]
PROBE = (b"/probe", b"")


def request(path, body):
    return b"POST %s HTTP/1.1\r\nhost: a\r\ncontent-length: %d\r\n\r\n%s" % (path, len(body), body)


STREAM = b"".join(request(*each) for each in SENT)
FIRST = len(request(*SENT[0]))


def read_reply(peer):
    """What the handler saw and when, or None if no whole 200 came."""
    try:
        length = None
        if not peer.readline().startswith(b"HTTP/1.1 200 "):
            return None
        while (line := peer.readline()) != b"\r\n":
            if not line:
                return None
            name, _, value = line.partition(b":")
            if name.lower() == b"content-length":
                length = int(value)
        content = peer.read(length)
        if len(content) != length:
            return None
        at, method, target, body = content.split(b" ", 3)
        return int(at), method == b"POST" and (target, body), time.monotonic_ns()
    except (OSError, TypeError, ValueError):
        return None


def trial(port, cut, swap=False):
    """The marks of one connection, and whether the first request was handled
    before the second piece was sent."""
    marks = []
    with socket.create_connection(("127.0.0.1", port), 5) as peer, peer.makefile("rb") as replies:
        peer.settimeout(2)
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        begin = time.monotonic_ns()
        marks += [("sent", 1, begin), ("sent", 2, begin)]
        peer.sendall(STREAM[:cut])
        time.sleep(.005)
        second = time.monotonic_ns()
        try:
            peer.sendall(STREAM[cut:])
        except OSError:
            pass  # Closed early. The missing replies say so.
        got = [reply for reply in (read_reply(replies), read_reply(replies)) if reply]
        handled = [at for at, _, _ in got]
        for number, (at, seen, came) in enumerate(got, 1):
            if not begin <= at <= came:
                raise RuntimeError("the server's clock is not CLOCK_MONOTONIC")
            marks.append(("handled", number, at))
        if swap:
            got = [(at, seen, came) for (at, _, came), (_, seen, _) in zip(got, reversed(got))]
        for _, seen, came in got:
            if seen in SENT:
                marks.append(("answered", SENT.index(seen) + 1, came))
        try:
            peer.sendall(request(*PROBE))
            probe = read_reply(replies)
        except OSError:
            probe = None
        # Zero, or at least one byte.
        marks.append(("left_over", 0 if probe and probe[1] == PROBE else 1, time.monotonic_ns()))
    # A stable sort keeps the order above for equal times.
    return sorted(marks, key=lambda mark: mark[2]), bool(handled) and handled[0] < second


def serve(name, command):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    child = subprocess.Popen([*command, str(port)], stdout=subprocess.DEVNULL)
    for _ in range(500):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return child, port
        except OSError:
            if child.poll() is not None:
                break
            time.sleep(.02)
    child.kill()
    raise RuntimeError(f"{name} did not start")


def record(name, command):
    child, port = serve(name, command)
    try:
        trial(port, FIRST)  # The first request also pays for startup.
        with ThreadPoolExecutor(8) as pool:
            runs = list(pool.map(lambda cut: trial(port, cut), range(1, len(STREAM))))
        control = trial(port, FIRST, swap=True)[0]
    finally:
        child.kill()
        child.wait()
    early = sum(before for _, before in runs)
    text = [f"-- {name}: request 1 was handled before the second piece was sent in {early} of the",
            f"-- {len(STREAM) - FIRST} cuts that leave it whole in the first piece."]
    def write(title, marks, expect):
        text.extend(["", f'trace "{title}"', "  from scenario 1 seed 0", f"  expect {expect}"])
        text.extend(f"  {mark}(1, {value}) {at}" for mark, value, at in marks)
    for cut, (marks, _) in enumerate(runs, 1):
        write(f"{name}, cut {cut}", marks, "holds")
    write(f"{name}, control, the driver swaps the replies", control, "violates replies_in_request_order")
    print(f"{name}: {len(runs)} cuts, {early} of {len(STREAM) - FIRST} answered between the pieces", flush=True)
    return text


def main(out, names):
    text = ["-- Marks of vigil/models/framing.vigil recorded by tests/framing/marks/run.py.",
            "-- Times are ns on CLOCK_MONOTONIC. The server's handler gives the time of `handled`.",
            "-- `left_over(1, 0)` means that a third request on the connection was read correctly."]
    for name in names or SERVERS:
        text += ["", *record(name, SERVERS[name])]
    Path(out).write_text("\n".join(text) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
