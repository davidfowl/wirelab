"""Exercise one listening queue across two endpoint-plan hosts on Linux."""
from contextlib import ExitStack
from itertools import product
from pathlib import Path
import signal
import sys
import socket
import subprocess

from comparison.boundary.run import read_head
from spec.vigil.check import HERE, judge_text
from .blood.run import Blood, Peer, PREPARE_MS, WAIT, pending, require, timeout
from .rattle.run import Activation

ROOT = Path(__file__).resolve().parent
GENERATION = {"o": 1, "n": 2}
RATTLE = Path("src/rattle/bazel-bin/activation")


class CSharp(Blood):
    def __init__(self, stack, binary, listener, who, interval):
        self.who = who
        fd = listener.fileno()
        self.proc = stack.enter_context(subprocess.Popen(
            ["dotnet", binary, str(fd), "plan", who, str(interval)], pass_fds=(fd,),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
        stack.callback(self.abort)
        self.expect("ready")


def exercise(first, second):
    marks = []

    def mark(name, *values):
        suffix = "(" + ", ".join(map(str, values)) + ")" if values else ""
        marks.append(f"  {name}{suffix} {len(marks)}\n")

    def request(method_path, size=None, expect=False):
        peer = Peer(stack, listener.getsockname())
        fields = b"" if size is None else b"Content-Length: %d\r\n" % size
        if expect:
            fields += b"Expect: 100-continue\r\n"
        peer.sock.sendall(method_path + b" HTTP/1.1\r\nHost: a\r\nConnection: close\r\n" + fields + b"\r\n")
        return peer

    def reply(peer, event, payload):
        fields = read_head(peer.stream, 200)
        length = len(payload) + 2
        require("Transfer-Encoding" not in fields and fields.get_all("Content-Length") == [str(length)],
                f"{event}: expected a fixed-length echo")
        data = peer.stream.read(length)
        require(data[1:] == b":" + payload, f"{event}: wrong echo {data!r}")
        generation = GENERATION[data[:1].decode("ascii")]
        if event == "accepted":
            mark(event, generation)
        else:
            mark(event, generation, len(data) - 2)
        peer.close()

    def stop(server):
        server.command("stop", "stopping")
        mark("stopping", GENERATION[server.who])

    def drain(server, handlers):
        require(server.finish("drained") == {"handlers": handlers}, "unexpected handler count")
        mark("drained", GENERATION[server.who])

    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        _, old_host, original = first
        _, new_host, replacement = second
        old = old_host(stack, original, listener, "o", PREPARE_MS)
        new = new_host(stack, replacement, listener, "n", -1)
        body = b"abc"
        upload = request(b"POST /2", len(body), expect=True)
        old.command("go plan", "go")
        require(upload.stream.read(25) == b"HTTP/1.1 100 Continue\r\n\r\n", "missing upload grant")
        mark("grant", GENERATION[old.who], len(body))

        # Hold the old generation's only worker until after the replacement serves.
        queued = request(b"GET /3")
        waiting = pending(listener)
        require(waiting == 1, "GET did not queue")
        mark("queued", waiting)
        old.command("prepare", "prepared")
        require(pending(listener) == 1, "GET lost during preparation")
        mark("prepared")
        new.command("go plan", "go")
        reply(queued, "accepted", b"ok")

        # The listener allows four bytes. Only the selected endpoint refuses.
        oversize = len(body) + 1
        large = request(b"POST /2", oversize, expect=True)
        fields = read_head(large.stream, 413)
        require(fields.get_all("Content-Length") == ["0"] and "Transfer-Encoding" not in fields,
                "unexpected refusal framing")
        large.close()
        mark("refused", GENERATION[new.who], oversize)
        stream = request(b"POST /4", 3)
        stream.sock.sendall(b"xyz")
        reply(stream, "streamed", b"xyz")

        stop(old)
        require(old.proc.poll() is None, "old generation exited with an unfinished upload")
        upload.sock.sendall(body)
        reply(upload, "buffered", body)
        drain(old, 1)
        stop(new)
        drain(new, 2)
        require(pending(listener) == 0, "left a connection queued")

    name = f"{first[0]} to {second[0]}"
    trace = f'trace "{name}"\n  from scenario 1 seed 0\n  expect holds\n' + "".join(marks)
    ok, text = judge_text(HERE / "plan_handover.vigil", trace, "ms")
    require(ok and "every property holds" in text and "not judged" not in text, trace + text)
    print(f"{name}: queued GET, 413 before Continue, streaming echo and old upload passed Vigil")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("HTTP response checks require assertions")
    signal.signal(signal.SIGALRM, timeout)
    # Name C# and Blood to run without Rattle's native build.
    names = sys.argv[1:] or ["C#", "Blood", "Rattle"]
    require("Rattle" not in names or RATTLE.read_bytes() == RATTLE.with_suffix(".verdict").read_bytes(), "unverified activation")
    hosts = [("C#", CSharp, ROOT / "bin/Release/net11.0/Handover.dll"),
             ("Blood", Blood, ROOT / "blood/bin/host"), ("Rattle", Activation, RATTLE)]
    hosts = [host for host in hosts if host[0] in names]
    for first, second in product(hosts, repeat=2):
        signal.alarm(3 * WAIT)
        try:
            exercise(first, second)
        finally:
            signal.alarm(0)
