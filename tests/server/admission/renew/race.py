"""The #147 client can begin sending before the #157 worker recheck."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import tempfile

from tests.interop import server
from tests.library import busy_timeline as timeline, idle_slots
from tests.server.admission import ready
from tests.server.admission.probe import instrument
from tests.server.admission.recheck import run as recheck

from .run import CLIENT, EXAMPLES, HELLO, check_reply, finish, offer, process, require


def recorded():
    # Decision alone cannot tell the application its connection has ended.
    folder = Path(__file__).resolve().parents[1] / "busy_gap/results"
    joined = []
    for source in ("placements", "repeat"):
        for line in (folder / (source + ".jsonl")).read_text().splitlines():
            row = json.loads(line)
            for miss in row["misses"]:
                if "worker" not in miss:
                    continue
                w = miss["worker"]
                timeline.ordered(w["decision_ns"], w["follow"], w["sent"],
                                 w["read_cancel"], w["shutdown"], w["close"])
                joined.append((miss["index"], miss["number"], w["read_cancel"] - w["sent"]))
    require(len(joined) == 3, "missing joined failures")
    return joined


def exercise(app, log, skip):
    port = EXAMPLES["csharp"][1]
    # Use the existing one-slot hook. Hold a cancelled read until at least
    # one byte of the follow-up is visible at the server, then let it run.
    env = dict(os.environ, HTTP11_BUSY_CASE="1")
    with log.open("x") as out, server(["dotnet", app, str(port), "1"], port, env=env, stderr=out):
        ready.wait_for_probe(log)
        with process(CLIENT, port) as child:
            offer(child, b"/")
            check_reply(child, 1, 0, HELLO)
            owner = [r.port for r in timeline.events(log) if r.name == "accept"][-1]
            with closing(idle_slots.Client(port)) as waiter:
                waiter.peer.sendall(idle_slots.GET)
                timeline.until(log, owner, "held")
                offer(child, b"/")
                if skip:
                    require(finish(child, 1) in (b"IOException", b"EndOfStreamException",
                                                 b"InvalidDataException"), "expected a lost GET")
                else:
                    check_reply(child, 1, 0, HELLO)
                    require(not finish(child), "unexpected diagnostic")
                waiter.reply()
                timeline.until(log, waiter.peer.getsockname()[1], "replied")
    own = sorted((e for e in timeline.events(log) if e.port == owner), key=lambda e: e.ns)
    queued = timeline.one(own, "queued_input")
    timeline.ordered(timeline.one(own, "retire").ns, timeline.one(own, "held").ns, queued.ns)
    reads = [e for e in own if e.name == "recheck_read"]
    replies = [e for e in own if e.name == "replied"]
    require(queued.value > 0 and len(replies) == 2 - int(skip), "wrong input or reply count")
    require(len(reads) == int(not skip), "wrong number of recovery reads")
    if reads:
        require(reads[0].value > 0, "recovery read must be positive")
        timeline.ordered(queued.ns, reads[0].ns, replies[-1].ns)
    print("skip" if skip else "current", "queued", queued.value, "read",
          sum(e.value for e in reads), "owner replies", len(replies), "waiter verified")


if __name__ == "__main__":
    require(__debug__, "response assertions required")
    print("Saved client, follow-up and ns from send completion to cancellation log", recorded())
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        app = recheck.build(work)
        exercise(app, work / "current.log", False)
        instrument(work / "src/csharp/Wire.cs", [
            ("if (transport is NetworkStream { DataAvailable: true })",
             "if (transport is NetworkStream { DataAvailable: true } && end != 0)"),
        ])
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                       cwd=work / "examples/csharp", check=True, timeout=300)
        exercise(app, work / "skip.log", True)
