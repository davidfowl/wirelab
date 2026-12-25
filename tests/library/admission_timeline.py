"""Which event was still pending at the C# idle admission deadline? (#114)"""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from tests.interop import server
from tests.library import idle_slots
from tests.server.admission.probe import ROOT, build

LIMIT = int(idle_slots.LIMIT * 1_000_000_000)
DELAY_MS = LIMIT // 1_000_000 + 250  # Cross the target even if the queue is visible immediately.
MARKERS = ("queued", "retire", "release", "accept", "respond", "received")
EXPECTED = {"normal": "onTime", "batch": "onTime", "before": "retire", "after": "accept", "reader": "received"}


@dataclass(frozen=True, order=True)
class Event:
    ns: int
    name: str
    slot: int
    port: int


def events(log):
    for line in log.splitlines():
        if line.startswith("trace "):
            _, ns, name, slot, port = line.split()
            yield Event(int(ns), name, int(slot), int(port))


def one(rows, name):
    matches = [row for row in rows if row.name == name]
    if len(matches) != 1:
        raise ValueError(f"expected one {name}, found {len(matches)}")
    return matches[0]


def classify(t, limit=LIMIT):
    """At equality intermediate markers are complete. The final target is strict."""
    if t["received"] - t["start"] < limit:
        return "onTime"
    for marker in MARKERS[:-1]:
        if t[marker] - t["start"] > limit:
            return marker
    return "received"


def correlate(client, rows):
    # Logging threads can publish out of order. Many workers can be retired
    # for one queued socket. Only the one which accepts it explains its wait.
    rows = sorted(rows)
    start, end = client["start"], client["received"]
    if not 0 <= start <= client["connected"] <= client["sent"] <= end:
        raise ValueError("invalid client clock")
    window = [row for row in rows if start <= row.ns <= end]
    accepted = one((r for r in window if r.port == client["port"]), "accept")
    slot = [r for r in window if r.slot == accepted.slot]
    release = one(slot, "release")
    retire = one(slot, "retire")
    if not 0 <= accepted.slot < idle_slots.SLOTS["csharp"] or min(release.port, accepted.port) <= 0:
        raise ValueError("missing peer identity")
    if retire.port != release.port or release.port == accepted.port:
        raise ValueError("retirement and release must refer to the same incumbent")
    # No other connection may take that slot between retirement and admission.
    one(slot, "accept")
    # One queued client can survive more than one watcher tick while
    # retiring workers release their slots. Start at the first observation.
    polls = [r for r in window if r.name == "queued"]
    if not polls or any(r.ns > accepted.ns or r.slot != -1 or r.port != 0 for r in polls):
        raise ValueError("missing or unrelated queue observation")
    queued = polls[0]
    old_polls = [r.ns for r in rows if r.name == "poll" and r.ns <= queued.ns]
    response = one((r for r in slot if r.port == accepted.port), "respond")
    t = dict(client, slot=accepted.slot, replaced=release.port, queued=queued.ns,
             retire=retire.ns, release=release.ns, accept=accepted.ns, respond=response.ns)
    stamps = [start, *(t[k] for k in MARKERS)]
    if stamps != sorted(stamps):
        raise ValueError("inconsistent server order or clock domain")
    if any(r.name == "second_scan" for r in window):
        second = one(window, "second_scan")
        retired = [r for r in window if r.name == "retire"]
        slots = idle_slots.SLOTS["csharp"]
        expected = min(32, max(1, slots // 8))
        if (len(polls) < 2 or not queued.ns <= retire.ns <= polls[1].ns <= second.ns <= release.ns
                or any(r.name == "release" and r.ns < second.ns for r in window)
                or any(not queued.ns <= r.ns <= polls[1].ns or not 0 <= r.slot < slots or r.port <= 0
                       for r in retired)
                or len(retired) != expected or len({r.slot for r in retired}) != expected):
            raise ValueError("one waiting client must retire only the first batch before release")
        t.update(second_scan=second.ns, retired=len(retired))
    if old_polls:
        t["last_empty_poll"] = old_polls[-1]
    # A client may finish before the server's write continuation runs.
    replies = [r for r in rows if r.slot == accepted.slot and r.port == accepted.port and r.name == "replied"]
    if replies:
        t["replied"] = one(replies, "replied").ns
        if t["replied"] < t["respond"]:
            raise ValueError("response completion preceded dispatch")
    return t


def run(app, case, folder, work):
    port = idle_slots.EXAMPLES["csharp"][1]
    env = dict(os.environ, HTTP11_TRACE_DELAY=case, HTTP11_TRACE_MS=str(DELAY_MS))
    client = {}
    log = folder / (case + ".log")
    summary = folder / (case + ".json")
    miss = None
    try:
        with log.open("w") as output, server(["dotnet", app, str(port)], port, env=env, stderr=output):
            idle_slots.idle(port, idle_slots.SLOTS["csharp"], False, trace=client,
                            before_reply=(lambda: time.sleep(DELAY_MS / 1000)) if case == "reader" else None)
    except idle_slots.AdmissionMiss as error:
        miss = error
    finally:
        summary.write_text(json.dumps(client) + "\n")

    t = correlate(client, events(log.read_text()))
    if case == "batch" and "second_scan" not in t:
        raise AssertionError("missing second watcher scan")
    cut = classify(t)
    summary.write_text(json.dumps(dict(t, pending=cut, limit=LIMIT)) + "\n")
    offsets = " ".join(f"{k}={(t[k]-t['start'])/1e6:.3f}" for k in MARKERS)
    print(f"{case} slot {t['slot']} port {t['port']} ms {offsets} pending={cut}", flush=True)
    if case == "batch":
        print(f"one waiter, {t['retired']} selections, second scan at {(t['second_scan']-t['start'])/1e6:.3f} ms")
    if EXPECTED[case] == "onTime" and miss is not None:
        # Stop at the first real miss. Verify the evidence without starting
        # another process or confusing the failed run with a passing control.
        prove(work, [t])
        raise miss
    if cut != EXPECTED[case] or (miss is None) != (EXPECTED[case] == "onTime"):
        raise AssertionError(f"{case}: expected {EXPECTED[case]}, got {cut}") from miss
    if case == "reader" and t.get("replied", t["received"]) > t["start"] + LIMIT:
        raise AssertionError("slow reader control needs a completed server write within budget")
    return t


def prove(work, traces):
    # Instantiate the checked partition with actual integer timestamps.
    # No floating-point display value is fed to Lean.
    module = "AdmissionTimeline"
    shutil.copy(ROOT / "lean" / (module + ".lean"), work)
    replay = [f"import {module}", f"open {module}"]
    for t in traces:
        args = ", ".join(str(t[k]) for k in ("start", "connected", *MARKERS))
        replay.append(f"example : interval ⟨{args}⟩ {LIMIT} .{classify(t)} := by "
                      "rw [← agreement (by simp [Ordered])]; decide")
    (work / "Replay.lean").write_text("\n".join(replay) + "\n")
    for name in (module, "Replay"):
        proc = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                              env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        if proc.returncode or "sorryAx" in proc.stdout:
            raise RuntimeError(proc.stdout)
    print(f"Lean checked {len(traces)} observed intervals", flush=True)


def replay(summary):
    stored = json.loads(summary.read_text())
    client = {k: stored[k] for k in ("start", "connected", "sent", "received", "port")}
    if any(type(n) is not int or n < 0 for n in client.values()):
        raise ValueError("invalid client observation")
    t = correlate(client, events(summary.with_suffix(".log").read_text()))
    if stored != dict(t, pending=classify(t), limit=LIMIT):
        raise ValueError("summary differs from trace or target changed")
    print(f"{summary} pending={classify(t)} elapsed={t['received'] - t['start']} ns")
    return t


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", nargs="+", type=Path, help="check recorded JSON and sibling logs without servers")
    mode.add_argument("--keep", type=Path, help="new directory for raw logs and nanosecond summaries")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        if args.replay:
            prove(work, [replay(path) for path in args.replay])
            raise SystemExit
        app = build(work)
        folder = args.keep or work / "observations"
        folder.mkdir()
        try:
            prove(work, [run(app, case, folder, work) for case in EXPECTED])
        except Exception as error:
            if not args.keep:
                folder = Path(tempfile.mkdtemp(prefix="admission-failure-"))
                shutil.copytree(work / "observations", folder, dirs_exist_ok=True)
            error.add_note(f"First failure retained in {folder.resolve()}")
            raise
