"""Send the four schedules of vigil/models/reuse.vigil to real servers and write
what happened as marks for `vigil judge`.

    python -m tests.framing.reuse.run OUT.trace [server ...]

Three requests go on one connection. Each reply repeats the target and the
authority its handler saw. Reply n is the answer to request n only if it
repeats both exactly: then the mark is `reply`, otherwise `mismatched`, and
`unanswered` if no whole reply came. The three controls are a small server
with each of the scenario's mistakes."""
from pathlib import Path
import socket
import sys
import time

from tests.framing.marks.run import serve

HERE = Path(__file__).resolve().parent
SERVERS = {
    "csharp": ["dotnet", str(HERE / "csharp/bin/Release/net11.0/Reuse.dll")],
    "blood": [str(HERE / "blood/reuse")],
    "c17": [str(HERE / "c17/reuse")],
}
MISTAKES = ["stale_target", "stale_host", "drop_readahead"]
# The scenarios of the model, in its order: three (target, host), and whether
# the first two requests go in one write.
SCHEDULES = [
    ("three identical GETs", [(b"/a", b"x"), (b"/a", b"x"), (b"/a", b"x")], False),
    ("change the target: /a /b /a", [(b"/a", b"x"), (b"/b", b"x"), (b"/a", b"x")], False),
    ("change Host: x y x", [(b"/a", b"x"), (b"/a", b"y"), (b"/a", b"x")], False),
    ("two requests in one write", [(b"/a", b"x"), (b"/a", b"x"), (b"/a", b"x")], True),
]
# What `judge` must say of each control on each schedule. A mismatched or
# missing reply also leaves fewer than three replies, and is not a run of the
# scenario.
CAUGHT = {
    ("stale_target", 1): "conformance, no_reply_to_another_request, three_replies",
    ("stale_host", 2): "conformance, no_reply_to_another_request, three_replies",
    ("drop_readahead", 3): "conformance, none_unanswered, three_replies",
}


# Every mark the scenario makes is one this driver can see, so `judge` also asks
# whether the recording is a run of the scenario at all.
OBSERVES = "  observes reply, mismatched, unanswered"


def request(target, host):
    return b"GET %s HTTP/1.1\r\nhost: %s\r\n\r\n" % (target, host)


def read_reply(replies):
    """The (target, authority) a handler saw, or None if no whole 200 came."""
    try:
        length = None
        if not replies.readline().startswith(b"HTTP/1.1 200 "):
            return None
        while (line := replies.readline()) != b"\r\n":
            if not line:
                return None
            name, _, value = line.partition(b":")
            if name.lower() == b"content-length":
                length = int(value)
        content = replies.read(length)
        if len(content) != length:
            return None
        target, _, host = content.partition(b" ")
        return target, host
    except (OSError, TypeError, ValueError):
        return None


def trial(port, sent, together):
    marks = []
    with socket.create_connection(("127.0.0.1", port), 5) as peer, peer.makefile("rb") as replies:
        peer.settimeout(2)  # the scenario's client waits 2 s for a reply
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        writes = [request(*sent[0]) + request(*sent[1])] if together else [request(*sent[0]), request(*sent[1])]
        for write in writes + [request(*sent[2])]:
            peer.sendall(write)
            time.sleep(.005)  # so that each write is a read of its own
        for number, wanted in enumerate(sent, 1):
            seen = read_reply(replies)
            mark = "unanswered" if seen is None else "reply" if seen == wanted else "mismatched"
            marks.append((mark, number, time.monotonic_ns()))
            if seen is None:
                break
    return marks


def record(name, command, expect=lambda index: "holds"):
    child, port = serve(name, command)
    text = []
    try:
        trial(port, SCHEDULES[0][1], False)  # The first request also pays for startup.
        for index, (title, sent, together) in enumerate(SCHEDULES):
            text += ["", f'trace "{name}, {title}"', f"  from scenario {index + 1} seed 0", OBSERVES, f"  expect {expect(index)}"]
            text += [f"  {mark}(1, {number}) {at}" for mark, number, at in trial(port, sent, together)]
    finally:
        child.kill()
        child.wait()
    print(f"{name}: {len(SCHEDULES)} schedules", flush=True)
    return text


def main(out, names):
    text = ["-- Marks of vigil/models/reuse.vigil recorded by tests/framing/reuse/run.py.",
            "-- Times are ns on CLOCK_MONOTONIC. `reply(1, n)` means that reply n repeated the",
            "-- target and the authority of request n. The controls are tests/framing/reuse/control.py."]
    for name in names or SERVERS:
        text += record(name, SERVERS[name])
    for mistake in MISTAKES:
        caught = lambda index, mistake=mistake: ("violates " + CAUGHT[mistake, index]) if (mistake, index) in CAUGHT else "holds"
        text += record(f"control {mistake}", [sys.executable, str(HERE / "control.py"), mistake], caught)
    Path(out).write_text("\n".join(text) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
