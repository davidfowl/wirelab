"""#157. Deliver a follow-up after cancellation but before the worker's final sample."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from tests.interop import server
from tests.library import busy_timeline as timeline, idle_slots as idle
from tests.server.admission import busy_probe, ready
from tests.server.admission.cancel_window.validate import slot_history, waiter_reply
from tests.server.admission.probe import instrument


def build(work):
    app = busy_probe.build(work)
    lib = work / "src/csharp"
    # Only the first cancellation is gated. On the fresh idle interval the
    # worker must release the slot normally, without any more client input.
    instrument(lib / "Wire.cs", [
        ("var retiring = waiting;", """var retiring = waiting;
            await retiring.Trace.BeforeSample();"""),
    ])
    instrument(lib / "Http11/BusyTrace.cs", [
        ("internal void Cancelled()", """bool sampled;
    internal async Task BeforeSample()
    {
        if (sampled) return;
        sampled = true;
        Log("held");
        int required = int.Parse(Mode!);
        using var timeout = new CancellationTokenSource(Guard);
        while (peer.Available < required) await Task.Delay(1, timeout.Token);
        Log("queued_input", peer.Available);
    }

    internal void Cancelled()"""),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=work / "examples/csharp", check=True, timeout=300)
    return app


def exercise(port, log, count):
    now = time.monotonic_ns
    with closing(idle.Client(port)) as owner:
        peer = owner.peer.getsockname()[1]
        owner.get()
        warm = now()
        with closing(idle.Client(port)) as waiter:
            other = waiter.peer.getsockname()[1]
            waiter.peer.sendall(idle.GET)
            timeline.until(log, peer, "held")
            send = now()
            owner.peer.sendall(idle.GET[:count])
            suffix = None
            if count < len(idle.GET):
                timeline.until(log, peer, "recheck_read")
                suffix = now()
                owner.peer.sendall(idle.GET[count:])
            owner.reply()
            verified = now()
            # Leave both sides open. Only the next idle selection may give
            # the slot to the waiter. The owner must receive exactly two 200s.
            if owner.reader.read(1) != b"":
                raise AssertionError("unexpected additional response")
            waiter.reply()
            served = now()
            timeline.until(log, other, "replied")
    return dict(peer=peer, waiter=other, warm=warm, send=send, suffix=suffix,
                verified=verified, served=served)


def check(client, rows, count):
    rows = sorted(rows, key=lambda e: e.ns)
    if slot_history(rows) != (client["peer"], client["waiter"]):
        raise ValueError("wrong connections")
    waiter = waiter_reply([e for e in rows if e.port == client["waiter"]])
    own = [e for e in rows if e.port == client["peer"]]
    # Cancel can return to the watcher before or after the worker resumes.
    names = [e.name for e in own if e.name != "cancelled"]
    expected = ("accept idle read resume respond replied idle candidate retire "
                "held queued_input recheck_read read resume respond replied idle "
                "candidate retire read_cancel shutdown close release").split()
    if names != expected:
        raise ValueError(f"wrong recovery order: {names}")
    polls = [e.ns for e in rows if e.name == "queued"]
    cuts = [i for i, e in enumerate(own) if e.name == "idle"]
    for start, stop in ((cuts[1], cuts[2]), (cuts[2], len(own))):
        timeline.decision(own[start:stop], polls)

    def one(name):
        return timeline.one(own, name)

    read = one("recheck_read")
    if one("queued_input").value != count or not 0 < read.value <= count:
        raise ValueError("wrong queued or received byte count")
    initial, recovered = [e for e in own if e.name == "read"]
    if not 0 < initial.value <= len(idle.GET) or recovered.value != read.value:
        raise ValueError("inconsistent read results")
    if (client["suffix"] is None) != (count == len(idle.GET)):
        raise ValueError("wrong segmentation")
    first, second = [e for e in own if e.name == "respond"]
    timeline.ordered(first.ns, client["warm"], one("held").ns, client["send"],
                     one("queued_input").ns, read.ns, client["suffix"] if count == 1 else read.ns,
                     second.ns, client["verified"], client["served"])
    timeline.ordered(one("release").ns, waiter.ns, client["served"])
    elapsed = client["served"] - own[cuts[2]].ns
    if elapsed >= idle.LIMIT * 1e9:
        raise AssertionError("missed admission after fresh idle interval")
    print(f"{count} queued, {read.value} read, two owner replies, waiter after {elapsed / 1e6:.3f} ms of fresh wait")


def capture(root):
    root.mkdir(parents=True)
    port = idle.EXAMPLES["csharp"][1]
    with tempfile.TemporaryDirectory() as tmp:
        app = build(Path(tmp))
        for count in (1, len(idle.GET)):
            log = root / f"{count}.log"
            env = dict(os.environ, HTTP11_BUSY_CASE=str(count))
            with log.open("x") as out, server(["dotnet", app, str(port), "1"], port, env=env, stderr=out):
                ready.wait_for_probe(log)
                client = exercise(port, log, count)
            (root / f"{count}.json").write_text(json.dumps(client, indent=2) + "\n")


def replay(root):
    for count in (1, len(idle.GET)):
        check(json.loads((root / f"{count}.json").read_text()),
              list(timeline.events(root / f"{count}.log")), count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.live:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "capture"
            capture(root)
            replay(root)
    else:
        if args.keep:
            capture(args.keep)
        replay(args.keep or args.replay)
