"""Run the live HTTP/1.1 examples on Linux loopback and check the application bytes."""
import argparse
from contextlib import ExitStack, contextmanager
from http.client import HTTPResponse
import json
from pathlib import Path
import select
import socket
import subprocess
import time

from bench.library import memory, process_clock
from comparison.boundary.run import read_head, receive
from tests.library.consumers import request

HOSTS = {
    "csharp": ["dotnet", "examples/live/csharp/bin/Release/net11.0/Live.dll"],
    "blood": ["examples/live/blood/bin/live"],
    "rattle": ["src/rattle/bazel-bin/live"],
}
PAYLOAD = bytes(range(256)) + b"\r\nGET / HTTP/1.1\r\n"
SWITCH = request(b"GET", b"/upgrade", b"Connection: Upgrade\r\nUpgrade: echo\r\n")


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def launch(command, timeout):
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            assert select.select([process.stdout], [], [], timeout)[0], "startup timeout"
            ready = process.stdout.readline()
            assert ready == b"ready\n", ready
            yield process
        finally:
            if process.poll() is None:
                process.kill()


def events(stack, connect):
    peer = stack.enter_context(connect())
    peer.sendall(request(b"GET", b"/events"))
    stream = stack.enter_context(HTTPResponse(peer))
    stream.begin()
    assert stream.status == 200 and stream.chunked
    assert stream.headers.get_content_type() == "text/event-stream"
    return stream


def check_event(stream, number):
    expected = b"data: %d\n\n" % number
    data = stream.read(len(expected))
    assert data == expected, (number, data)


def check_poll(connect, poll_ms):
    with connect() as poller, poller.makefile("rb") as reader:
        poller.sendall(request(b"GET", b"/poll?after=0"))
        # The later POST can win the scheduling race. A version keeps it observable.
        assert not select.select([poller], [], [], poll_ms / 4000)[0], "early response"
        with connect() as sender, sender.makefile("rb") as result:
            sender.sendall(request(b"POST", b"/message", b"Content-Length: %d\r\n" % len(PAYLOAD)) + PAYLOAD)
            receive(result, 204, b"")
        receive(reader, 200, PAYLOAD)
        start = time.monotonic()
        poller.sendall(request(b"GET", b"/poll?after=1"))
        receive(reader, 204, b"")
        elapsed = (time.monotonic() - start) * 1000
        assert elapsed >= poll_ms - 1, ("early poll timeout", elapsed)
        return round(elapsed, 2)


def check_duplex(connect):
    with connect() as peer, HTTPResponse(peer) as response:
        peer.sendall(request(b"POST", b"/duplex", b"Transfer-Encoding: chunked\r\n"))
        for i, data in enumerate((PAYLOAD, b"\x00", PAYLOAD[::-1])):
            peer.sendall(b"%x\r\n" % len(data) + data + b"\r\n")
            if not i:
                response.begin()
                assert response.status == 200 and response.chunked
            # Never send the next piece until the entire previous one comes back.
            assert response.read(len(data)) == data
        peer.sendall(b"0\r\n\r\n")
        assert response.read() == b""


def switch(peer, reader):
    # Include bytes after the HTTP head in the same write, then echo again.
    peer.sendall(SWITCH + PAYLOAD)
    fields = read_head(reader, 101)
    assert fields.get("Upgrade") == "echo" and fields.get("Connection", "").lower() == "upgrade"
    assert reader.read(len(PAYLOAD)) == PAYLOAD
    peer.sendall(PAYLOAD[::-1])
    assert reader.read(len(PAYLOAD)) == PAYLOAD[::-1]


def stall(peer, reader):
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
    switch(peer, reader)
    # Stop consuming the echoes, with a finite sender budget. Kernel buffers
    # also count toward bytes accepted here. Report what the caller observed.
    peer.setblocking(False)
    payload = bytes(range(256)) * 256
    sent = 0
    while sent < 16 * 1024 * 1024:
        if not select.select([], [peer], [], 0.1)[1]:
            return {"sent": sent, "send_wait": True}
        try:
            sent += peer.send(payload)
        except BlockingIOError:
            continue
    return {"sent": sent, "send_wait": False}


def sample(pid):
    return dict(rss_kib=memory(pid, "status", "VmRSS"), peak_kib=memory(pid, "status", "VmHWM"),
                threads=len(list(Path(f"/proc/{pid}/task").iterdir())))


def exercise(name, args, fill):
    count = args.slots if fill else args.streams
    address = ("127.0.0.1", port())
    timeout = 5 + max(args.event_ms, args.poll_ms, args.grace_ms) / 1000
    def connect():
        return socket.create_connection(address, timeout)
    command = HOSTS[name] + list(map(str, [address[1], args.slots, args.event_ms, args.poll_ms, args.grace_ms]))
    with launch(command, timeout) as server, ExitStack() as stack:
        cpu = process_clock(server.pid)
        start_cpu = cpu()
        start = time.monotonic()
        result = dict(host=name, mode="full" if fill else "mixed", before=sample(server.pid), settings=vars(args))
        streams = []
        for _ in range(count):
            stream = events(stack, connect)
            check_event(stream, 0)
            streams.append(stream)
        result["open"] = sample(server.pid)

        if not fill:
            # Keep these streams open through an independent poll, a non-reading
            # upgraded client and a second event reader that leaves mid-response.
            with connect() as slow, slow.makefile("rb") as echo:
                result["stall"] = stall(slow, echo)
                with ExitStack() as drop:
                    check_event(events(drop, connect), 0)
                result["poll_ms"] = check_poll(connect, args.poll_ms)
                if name != "rattle":
                    check_duplex(connect)
                    result["duplex"] = "passed"
                else:
                    result["duplex"] = "unsupported (#83)"
                result["stalled"] = sample(server.pid)

        # Leave one reader a full interval behind, then require it to catch up.
        for n in range(1, args.events):
            for stream in streams[:-1]:
                check_event(stream, n)
            if n > 1:
                check_event(streams[-1], n - 1)
        check_event(streams[-1], args.events - 1)
        result["active_seconds"] = round(time.monotonic() - start, 3)
        result["cpu_ms"] = round((cpu() - start_cpu) / 1e6, 2)
        result["before_stop"] = sample(server.pid)
        stop = time.monotonic()
        server.stdin.write(b"stop\n")
        server.stdin.flush()
        assert server.wait(timeout=timeout) == 0
        result["stop_ms"] = round((time.monotonic() - stop) * 1000, 2)
        result["outcome"] = server.stdout.read().decode().strip()
        assert result["outcome"] == "stopped Drained", result
        counts = []
        for stream in streams:
            n = args.events
            # HTTPResponse requires the zero chunk even after the last event.
            while True:
                expected = b"data: %d\n\n" % n
                data = stream.read(len(expected))
                if not data:
                    break
                assert data == expected, (n, data)
                n += 1
            counts.append(n)
        result["event_counts"] = counts
        return result


def parse_options(argv=None):
    if not __debug__:
        raise RuntimeError("run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fill", action="store_true", help="also open one event stream per slot on a fresh process")
    parser.add_argument("hosts", nargs="+", choices=HOSTS)
    for name, default in (("slots", 8), ("streams", 4), ("events", 4), ("event-ms", 1000),
                          ("poll-ms", 500), ("grace-ms", 2000)):
        parser.add_argument("--" + name, type=int, default=default)
    args = parser.parse_args(argv)
    if min(args.slots, args.streams, args.event_ms, args.poll_ms, args.grace_ms) < 1 or args.events < 2:
        parser.error("use positive settings and at least two events")
    if args.slots < args.streams + 4:
        parser.error("leave four slots for the stalled, departing, polling and posting clients")
    return args


def main():
    args = parse_options()
    for name in args.hosts:
        print(json.dumps(exercise(name, args, False)), flush=True)
        if args.fill:
            print(json.dumps(exercise(name, args, True)), flush=True)


if __name__ == "__main__":
    main()
