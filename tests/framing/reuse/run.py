"""Walk the plans of vigil/models/reuse.vigil against real servers and write what
happened as marks for `vigil judge`.

    python -m tests.framing.reuse.run OUT.trace [server ...]

Three requests go on one connection. Each reply repeats the target and the
authority its handler saw. Reply n is the answer to request n only if it
repeats both exactly: then the mark is `reply`, otherwise `mismatched`, and
`unanswered` if no whole reply came. The three controls are a small server
with each of the scenario's mistakes."""
import json
from pathlib import Path
import socket
import subprocess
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
ROOT = HERE.parents[2]
MODEL = ROOT / "vigil/models/reuse.vigil"


def plans():
    """The runs of the model, as `vigil plans` writes them out: steps to do, and
    steps where an answer is due. Nothing is retyped here, so this driver cannot
    drift from the model."""
    out = subprocess.run([ROOT / "vigil/bin/vigil", "plans", MODEL], capture_output=True, text=True, check=True).stdout
    return [json.loads(line) for line in out.splitlines()]


# What `judge` must say of each control on each schedule. A mismatched or
# missing reply also leaves fewer than three replies, and is not a run of the
# scenario.
CAUGHT = {
    ("stale_target", 1): "conformance, no_reply_to_another_request, three_replies",
    ("stale_host", 2): "conformance, no_reply_to_another_request, three_replies",
    ("drop_readahead", 3): "conformance, none_unanswered, three_replies",
}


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


def text(value):
    """A value of a plan as a trace writes it."""
    return "none" if value is None else json.dumps(value)


def trial(port, steps):
    """Walk the steps: write where one says so, and read a reply where one is due."""
    marks, sent, number = [], [], 0
    with socket.create_connection(("127.0.0.1", port), 5) as peer, peer.makefile("rb") as replies:
        peer.settimeout(2)  # the scenario's client waits 2 s for a reply
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for step in steps:
            if "do" in step:
                assert step["do"] == "wrote", step
                _, *parts = step["args"]
                # One request, or two in one write.
                asked = [(t.encode(), h.encode()) for t, h in zip(parts[::2], parts[1::2]) if t is not None]
                sent += asked
                marks.append((f"wrote({', '.join(map(text, step['args']))})", time.monotonic_ns()))
                peer.sendall(b"".join(request(*each) for each in asked))
                time.sleep(.005)  # so that each write is a read of its own
                continue
            number += 1
            seen = read_reply(replies)
            mark = "unanswered" if seen is None else "reply" if seen == sent[number - 1] else "mismatched"
            marks.append((f"{mark}(1, {number})", time.monotonic_ns()))
            if seen is None:
                break
    return marks


def record(name, command, expect=lambda index: "holds"):
    todo = plans()
    child, port = serve(name, command)
    lines = []
    try:
        trial(port, todo[0]["steps"])  # The first request also pays for startup.
        for index, plan in enumerate(todo):
            lines += ["", f'trace "{name}, {plan["name"]}"', f"  from scenario {plan['scenario']} seed 0",
                      f"  observes {', '.join(plan['observes'])}", f"  expect {expect(index)}"]
            lines += [f"  {mark} {at}" for mark, at in trial(port, plan["steps"])]
    finally:
        child.kill()
        child.wait()
    print(f"{name}: {len(todo)} schedules", flush=True)
    return lines


def main(out, names):
    lines = ["-- Marks of vigil/models/reuse.vigil recorded by tests/framing/reuse/run.py.",
             "-- Times are ns on CLOCK_MONOTONIC. `reply(1, n)` means that reply n repeated the",
             "-- target and the authority of request n. `wrote` says what one write held. The controls are tests/framing/reuse/control.py."]
    for name in names or SERVERS:
        lines += record(name, SERVERS[name])
    for mistake in MISTAKES:
        caught = lambda index, mistake=mistake: ("violates " + CAUGHT[mistake, index]) if (mistake, index) in CAUGHT else "holds"
        lines += record(f"control {mistake}", [sys.executable, str(HERE / "control.py"), mistake], caught)
    Path(out).write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
