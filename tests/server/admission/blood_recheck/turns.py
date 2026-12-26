"""One selected worker, one persistent waiter and a GET on every idle turn."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from .run import Client, GET, IDLE_MS, PORT, build, connect, event, port_lock

# Exercise the public default in src/blood/limits.blood. The listener must
# announce close on exactly the last reply without depending on client FIN.
REQUESTS = 100


def run(app):
    with port_lock(PORT), subprocess.Popen([app, str(PORT)], stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, bufsize=0) as proc:
        try:
            with closing(connect(proc)) as first:
                assert first.get().get("Connection", "").lower() != "close"
                start = time.monotonic_ns()
                with closing(Client(PORT)) as waiter:
                    waiter.peer.sendall(GET)
                    turns = []
                    for number in range(2, REQUESTS + 1):
                        age = event(proc, "selected")
                        first.peer.sendall(GET[:1])
                        proc.stdin.write(b"x")
                        assert event(proc, "received") == 1
                        first.peer.sendall(GET[1:])
                        fields = first.reply()
                        close = fields.get("Connection", "").lower() == "close"
                        assert close == (number == REQUESTS)
                        turns.append([number, age, close])
                    assert first.reader.read(1) == b""
                    waiter.reply()
                    elapsed = time.monotonic_ns() - start
                    return dict(sha256=hashlib.sha256(app.read_bytes()).hexdigest(),
                                turns=turns, waiter_ns=elapsed)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def replay(row, ordinary_hash):
    if row["sha256"] != ordinary_hash:
        raise ValueError("wrong ordinary probe")
    ages = []
    for number, (observed, age, close) in zip(range(2, REQUESTS + 1), row["turns"], strict=True):
        if (type(observed) is not int or observed != number or close is not (number == REQUESTS)
                or type(age) is not int or age < IDLE_MS * 1_000_000):
            raise ValueError("unexpected idle turn or close")
        ages.append(age)
    # The first idle turn can begin before the client verifies request 1.
    # All subsequent turns start after the waiter started its measurement.
    if type(row["waiter_ns"]) is not int or row["waiter_ns"] < sum(ages[1:]):
        raise ValueError("waiter interval too short for the recorded turns")
    print(len(ages), "protected arrivals, waiter ms", row["waiter_ns"] / 1e6)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    if sys.argv[1:] == ["--capture"]:
        with tempfile.TemporaryDirectory() as folder:
            print(json.dumps(run(build(Path(folder), old=False))))
    elif not sys.argv[1:]:
        here = Path(__file__).parent
        recorded = json.loads((here / "turns.json").read_text())
        with (here / "prefixes.jsonl").open() as stream:
            replay(recorded, json.loads(next(stream))["sha256"])
    else:
        raise SystemExit("use --capture for a new run or no options for replay")
