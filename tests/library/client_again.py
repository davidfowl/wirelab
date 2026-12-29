"""Judge what each client pool sends again against spec/vigil/client_again.vigil.

The peer marks each request that it got, and the pool's answer to its caller is the last mark.
--record replaces the traces that spec/vigil/check.py judges."""
import argparse
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import time

from tests.library.client_pool import Bench
from tests.library.clients import STREAMING

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "spec/vigil/client_again.vigil"
TRACE = ROOT / "spec/vigil/traces/client_again.trace"
CODES = {"200": 200, "failed ended": 1, "failed timedout": 2, "unopened": 0, "full": 0, "closed": 0}
# The scenarios of the model in their order, and what the test does in each.
RUNS = [dict(), dict(allowed=False), dict(tell="post"), dict(served=False), dict(part=b"HTTP/1.1 2"), dict(ends=2),
        dict(refuses=True), dict(work=1.2)]


def run(command, allowed=True, tell="send", served=True, part=b"", ends=1, refuses=False, work=0.0):
    """The marks of one request, each with its time in milliseconds."""
    with Bench(command, extra=("again",) if allowed else ()) as bench:
        connection = bench.one("/0") if served else None
        marks, start = [], time.monotonic()

        def mark(text):
            marks.append(f"  {text} {(time.monotonic() - start) * 1000:.0f}")

        mark("asked()")
        bench.tell(tell + " /1")
        sent = 0
        while True:
            if connection is None:
                # Either a connection comes, or the pool has given its answer.
                while bench.lines.empty() and (refuses and sent or not select.select([bench.listener], [], [], 0.002)[0]):
                    time.sleep(0.001)
                if not bench.lines.empty():
                    break
                connection = bench.accept()
            assert connection.request() == "/1"
            sent += 1
            mark(f"sent({sent})")
            if sent > ends:
                if work:
                    break  # Say nothing. What is left of the time ends it.
                connection.answer()
                break
            time.sleep(work)
            if refuses:
                bench.listener.close()
            if part:
                connection.answer(part)
            connection.peer.shutdown(socket.SHUT_WR)
            connection = None
        said = bench.lines.get(timeout=10).removeprefix("/1 ")
        mark(f"told({CODES[said]})")
        if not refuses:
            bench.nobody()
        return marks


def judge(text):
    with tempfile.NamedTemporaryFile("w", suffix=".trace") as file:
        file.write(text)
        file.flush()
        done = subprocess.run([ROOT / "vigil/bin/vigil", "judge", MODEL, file.name, "--unit", "ms"], text=True, capture_output=True)
    return done.returncode, done.stdout + done.stderr


def traces(name, command):
    lines = []
    for number, options in enumerate(RUNS, 1):
        lines += [f'trace "{name} {number}"', f"  from scenario {number} seed 0", "  expect holds", *run(command, **options), ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    rust = os.environ.get("RUST_CHECKS", "")
    commands = dict(STREAMING, rust=[rust]) | {name + "-async": [*command, "--async"] for name, command in
                                               dict(STREAMING, rust=[rust]).items() if name != "csharp"}
    recorded = ["-- Milliseconds. sent is what the peer got, told what the pool said. Written by tests/library/client_again.py.\n"]
    for name in args.names or [*STREAMING, "blood-async", "rattle-async"]:
        text = traces(name, commands[name])
        code, said = judge(text)
        assert code == 0 and said.count("every property holds") == len(RUNS), f"{name}: {said}\n{text}"
        print(name, len(RUNS), "runs of a request that may be sent again agree with the model", flush=True)
        recorded.append(text)
    if args.record:
        TRACE.write_text("\n".join(recorded))


if __name__ == "__main__":
    main()
