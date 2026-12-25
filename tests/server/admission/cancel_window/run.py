"""Send a GET after idle read cancellation or after send shutdown on Linux."""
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
from tests.server.admission.probe import instrument


def build(work):
    app = busy_probe.build(work)
    lib = work / "src/csharp"
    instrument(lib / "IdleSlots.cs", [
        ("Trace.Readable(bytes, seen);\n                    return false;\n                }",
         """Trace.Readable(bytes, seen);
                    return false;
                }
                Trace.Log("empty", bytes, seen);"""),
    ])
    instrument(lib / "Wire.cs", [
        ("retiring.EndIdleRead();", """await retiring.Trace.BeforeShutdown();
            retiring.EndIdleRead();"""),
    ])
    instrument(lib / "Http11/BusyTrace.cs", [
        ("internal void Cancelled()", """internal async Task BeforeShutdown()
    {
        if (Mode != "window") return;
        byte[] expected = { """ + ", ".join(map(str, idle.GET)) + """ };
        using var timeout = new CancellationTokenSource(Guard);
        while (peer.Available < expected.Length)
            await Task.Delay(1, timeout.Token);
        byte[] actual = new byte[expected.Length];
        int count = await peer.ReceiveAsync(actual.AsMemory(), SocketFlags.Peek, timeout.Token);
        Log("peek", count, count == expected.Length && actual.AsSpan().SequenceEqual(expected) ? 1 : 0);
    }

    internal void Cancelled()"""),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=work / "examples/csharp", check=True, timeout=300)
    return app


def exercise(port, log, trace, follow):
    now = time.monotonic_ns
    with closing(idle.Client(port)) as old:
        peer = old.peer.getsockname()[1]
        client = trace["client"] = dict(port=peer, sends=[now()], replies=[])
        old.get()
        client["replies"].append(now())
        waiter = trace["waiter"] = dict(start=now())
        with closing(idle.Client(port)) as new:
            waiter.update(connected=now(), port=new.peer.getsockname()[1])
            new.peer.sendall(idle.GET)
            waiter["sent"] = now()
            timeline.until(log, peer, "read_cancel" if trace["mode"] == "window" else "close")
            client["sends"].append(now())
            old.peer.sendall(follow)
            client["sent"] = now()
            if old.reader.read(1) != b"":
                raise AssertionError("unexpected reply byte after idle cancellation")
            client["eof"] = now()
            new.reply()
            waiter["received"] = now()
            timeline.until(log, waiter["port"], "replied")


def capture(root):
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        app = build(Path(tmp))
        ready.run(app, root / "ready.log")
        port = idle.EXAMPLES["csharp"][1]
        for case in ("window", "late", "altered"):
            mode = "late" if case == "late" else "window"
            folder = root / case
            folder.mkdir()
            trace = dict(mode=mode)
            log = folder / "server.log"
            env = dict(os.environ, HTTP11_BUSY_CASE=mode)
            try:
                with log.open("x") as out, server(["dotnet", app, str(port), "1"], port,
                                                  env=env, stderr=out):
                    ready.wait_for_probe(log)
                    follow = idle.GET.replace(b"example.org", b"example.net") if case == "altered" else idle.GET
                    exercise(port, log, trace, follow)
            finally:
                (folder / "clients.json").write_text(json.dumps(trace, indent=2) + "\n")


def check_ready(rows):
    from tests.server.admission.cancel_window.validate import slot_history, waiter_reply
    # ready.run verifies the HTTP bytes live. The retained server log
    # identifies the waiter only by its place in the accept sequence.
    rows = sorted(rows, key=lambda e: e.ns)
    owner, waiter = slot_history(rows)
    own = [e for e in rows if e.port == owner]
    polls = [e.ns for e in rows if e.name == "queued"]
    mark, poll, candidate, claim = timeline.decision(own, polls)
    # The watcher logs the return of Cancel independently of the worker.
    # It may also see the same unread G on more than one poll.
    expected = ("accept idle read resume respond replied idle parked "
                "read resume respond replied idle empty candidate retire "
                "read_cancel shutdown close release").split()
    if [e.name for e in own if e.name not in ("readable", "cancelled")] != expected:
        raise ValueError("incomplete first-byte control or inconsistent worker order")
    first, byte = [e for e in own if e.name == "read"]
    if not 0 < first.value <= len(idle.GET) or byte.value != 1:
        raise ValueError("expected an initial request and one byte of the next")
    _, held, fresh = [e for e in own if e.name == "idle"]
    parked = timeline.one(own, "parked")
    skips = [e for e in own if e.name == "readable"]
    if not skips or held.ns // timeline.MS != held.value or fresh != mark:
        raise ValueError("missing readable wait or wrong retirement stamp")
    for skipped in skips:
        if (skipped.value, skipped.extra) != (1, held.value):
            raise ValueError("wrong byte count or wait at readable check")
        if skipped.ns // timeline.MS - held.value < idle.IDLE_MS:
            raise ValueError("readable check before the idle floor")
        timeline.ordered(parked.ns, skipped.ns, byte.ns)
        if not any(parked.ns <= ns <= skipped.ns for ns in polls):
            raise ValueError("missing queued peer before readable check")
    empty = timeline.one(own, "empty")
    if (empty.value, empty.extra) != (0, mark.value) or candidate.extra > empty.ns // timeline.MS:
        raise ValueError("wrong availability check on fresh wait")
    timeline.ordered(poll, empty.ns)
    timeline.ordered(claim.ns, timeline.one(own, "cancelled").ns)
    waiter_reply([e for e in rows if e.port == waiter])


def replay(root):
    from tests.server.admission.cancel_window.validate import check
    check_ready(list(timeline.events(root / "ready.log")))
    for mode in ("window", "late"):
        folder = root / mode
        trace = json.loads((folder / "clients.json").read_text())
        if trace["mode"] != mode:
            raise ValueError("wrong capture")
        result = check(trace, list(timeline.events(folder / "server.log")))
        print(mode, result)
        if result["waiter_ns"] >= idle.LIMIT * 1e9:
            raise AssertionError("missed idle admission limit")

    folder = root / "altered"
    trace = json.loads((folder / "clients.json").read_text())
    rows = list(timeline.events(folder / "server.log"))
    event = timeline.one(rows, "peek")
    if (event.value, event.extra) != (len(idle.GET), 0):
        raise ValueError("expected a different GET of the same length")
    if trace["mode"] != "window" or check(trace, rows, expect_match=False)["waiter_ns"] >= idle.LIMIT * 1e9:
        raise ValueError("wrong altered schedule or missed idle admission limit")
    try:
        check(trace, rows)
    except ValueError as error:
        if str(error) != "expected the exact follow-up GET on the selected socket":
            raise
        print("Same-length replacement rejected:", error)
    else:
        raise AssertionError("altered GET passed as the original")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.keep:
        capture(args.keep)
    replay(args.keep or args.replay)
