"""Replay public listener timings and a separate private trace of slot starts."""
import argparse
from collections import Counter
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from tests.server.admission.probe import ROOT, instrument

HERE = Path(__file__).resolve().parent


def schedule():
    for mode in ("immediate", "held", "stop", "slots"):
        for length in ((1, 16, 99) if mode in ("immediate", "held") else (1,)):
            for trial in range(1, 4):
                yield mode, length, trial


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check(row, traced, *, legacy=False):
    mode, length = row["mode"], row["length"]
    capacity = 1 if mode == "stop" and not legacy else 2
    if not legacy:
        require(row.get("capacity") == capacity, "wrong listener capacity")
    events = row["events"]
    keys = [(e["kind"], e["id"]) for e in events]
    stamps = {key: i for i, key in enumerate(keys)}
    require(len(stamps) == len(keys), "duplicate event")
    last = 0
    for e in events:
        require(type(e["tick"]) is int and e["tick"] >= last and
                type(e["thread"]) is int and e["thread"] > 0, "invalid clock or thread")
        last = e["tick"]

    def at(kind, peer=""):
        return stamps[kind, peer]

    call, returned, stop, stopped = map(at, ("call", "return", "stop", "stopped"))
    require(call < returned < stopped and call < stop < stopped, "listener lifetime")
    peers = "abc" if mode == "slots" else "ab"
    serving = "a" if mode == "stop" else "ab"
    for peer in peers:
        require(at("connect", peer) < at("connected", peer) < at("send", peer)
                < at("sent", peer) < call, "not prequeued")
    for a, b in zip(peers, peers[1:]):
        require(at("sent", a) < at("connect", b), "connection order")
    ids = [f"a{i}" for i in range(1, length + 1)]
    admitted = ids + (["b1"] if "b" in serving else [])
    for kind in ("enter", "exit", "reply"):
        seen = [peer for event, peer in keys if event == kind]
        require(Counter(seen) == Counter(admitted), "wrong dispatch or reply set")
        require([p for p in seen if p.startswith("a")] == ids, "pipeline reordered")
    for peer in serving:
        require(at("sent", peers[-1]) < at("read", peer) < call and at("eof", peer) < stopped, "client lifetime")
    for req in admitted:
        require(call < at("enter", req) < at("exit", req) < at("reply", req)
                < at("eof", req[0]), "response order")
    for previous, current in zip(ids, ids[1:]):
        require(at("exit", previous) < at("enter", current), "overlapping A handlers")
    active = peak = 0
    for event, _ in keys:
        active += (event == "enter") - (event == "exit")
        peak = max(active, peak)
    require(active == 0 and peak == row["peak"] <= capacity, "admission bound")
    if mode in ("stop", "slots"):
        if mode == "slots":
            require(returned < stop, "stop before both slots started")
        require(max(stop, returned) < at("release") < stopped < at("backlog"), "stop schedule")
        for req in admitted:
            require(at("enter", req) < stop < at("release") < at("exit", req), "stop outside callback")
    else:
        require(max(at("eof", p) for p in serving) < stop, "stopped before EOF")
        if mode == "held":
            require(max(returned, at("enter", "a1"), at("eof", "b")) < at("release")
                    < at("exit", "a1"), "B did not finish independently")
            if not legacy:
                require(at("enter", "a1") < at("exit", "b1"), "callbacks did not overlap")

    def prefix(pos):
        return sum(at("enter", req) < pos for req in ids)

    b = at("enter", "b1") if "b" in serving else None
    caller = events[call]["thread"]
    inline = all(events[at("enter", req)]["thread"] == caller and at("enter", req) < returned
                 for req in admitted)
    frequency = row["frequency"]
    require(type(frequency) is int and frequency > 0, "invalid frequency")

    def ms(start, end):
        return round(1000 * (events[end]["tick"] - events[start]["tick"]) / frequency, 6)

    result = dict(mode=mode, length=length, trial=row["trial"], atB=prefix(b) if b else 0,
                  atReturn=prefix(returned), inline=inline, call_ms=ms(call, returned))
    if b is not None:
        result.update(client_ms=ms(at("sent", "b"), at("reply", "b1")),
                      dispatch_ms=ms(call, b), reply_ms=ms(b, at("reply", "b1")))
    if traced:
        slots = [str(i) for i in range(capacity)]
        registered = [i for kind, i in keys if kind == "slot"]
        require(sorted(registered) == slots, "wrong slot count")
        if legacy:
            require(registered == slots, "legacy slot launch order")
        last_slot = at("slot", registered[-1])
        require(call < at("slot", registered[0]) <= last_slot < returned, "slot launch order")
        if legacy and mode == "stop":
            require(stop < last_slot, "stop after second slot")
        if not legacy:
            # Registration must finish before acceptance. Neither attempts
            # nor completions need follow the registration order.
            require(last_slot < at("publish") < returned, "pool publication order")
            for i, (kind, slot) in enumerate(keys):
                if kind == "attempt":
                    require(slot in slots and at("publish") < i < stopped, "early accept attempt")
        result.update(atSlot=prefix(last_slot), startup_ms=ms(call, last_slot))
        owners = {}
        available = {slot: at("slot", slot) for slot in slots}
        for pos, (kind, identity) in enumerate(keys):
            if kind == "accept":
                peer, slot = identity
                require(peer in serving and peer not in owners and slot in slots
                        and at("slot", slot) < pos < at("enter", peer + "1"), "unexpected accept")
                if not legacy:
                    require(stamps.get(("attempt", slot), pos) < pos, "missing accept attempt")
                require(available[slot] < pos, "held slot reused" if mode in ("held", "slots")
                        else "slot still serving previous peer")
                available[slot] = at("exit", ids[-1] if peer == "a" else "b1")
                owners[peer] = slot
                if peer == "b":
                    result.update(bSlot=slot, accepted_ms=ms(call, pos), handler_ms=ms(pos, b))
        require(set(owners) == set(serving), "missing peer")
        if mode in ("held", "slots"):
            require(owners["a"] != owners["b"], "held slot reused")
    else:
        require(not any(k in ("slot", "publish", "attempt", "accept") for k, _ in keys), "unexpected probe")
    return result


def trace(work, project):
    # Resolve peers by endpoint. Accept continuations can run out of order.
    server = work / "src/csharp/Server.cs"
    instrument(server, [
        ("var slot = idle.Add(index);", "var slot = idle.Add(index); SlotTrace.Start(index);"),
        ("ready.SetResult(true);", "SlotTrace.Publish(); ready.SetResult(true);"),
        ("try { accepted = await listener.AcceptAsync(accepting); }",
         "try { SlotTrace.Attempt(index); accepted = await listener.AcceptAsync(accepting); }"),
        ("try { await Serve(accepted); }",
         "try { SlotTrace.Accept(index, accepted); await Serve(accepted); }"),
    ])
    with server.open("a") as out:
        out.write("""
public static class SlotTrace
{
    public static Action<int> Start = null!;
    public static Action Publish = null!;
    public static Action<int> Attempt = null!;
    public static Action<int, Socket> Accept = null!;
}
""")
    instrument(project / "Program.cs", [('Record("call");', """
        SlotTrace.Start = i => Record("slot", i.ToString());
        SlotTrace.Publish = () => Record("publish");
        var attempted = new bool[capacity];
        SlotTrace.Attempt = i =>
        {
            if (attempted[i]) return;
            attempted[i] = true;
            Record("attempt", i.ToString());
        };
        // TcpClient can represent the IPv4 loopback as IPv4-mapped IPv6.
        // Concurrent clients of this one loopback listener have distinct ports.
        static int Port(EndPoint? endpoint) => ((IPEndPoint)endpoint!).Port;
        SlotTrace.Accept = (i, sock) => Record("accept",
            (Port(sock.RemoteEndPoint) == Port(a.Client.LocalEndPoint) ? "a" :
             Port(sock.RemoteEndPoint) == Port(b.Client.LocalEndPoint) ? "b" : "c") + i);
        Record("call");""")])


def capture(path):
    with path.open("x") as output:
        for traced in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                shutil.copy(ROOT / "global.json", work)
                shutil.copytree(ROOT / "src/csharp", work / "src/csharp",
                                ignore=shutil.ignore_patterns("bin", "obj"))
                project = work / HERE.relative_to(ROOT)
                project.mkdir(parents=True)
                for name in ("Startup.csproj", "Program.cs"):
                    shutil.copy(HERE / name, project)
                if traced:
                    trace(work, project)
                subprocess.run(["dotnet", "build", "-c", "Release", "-v:q",
                                f"-p:PathMap={work}=/src"], cwd=project, check=True, stdout=sys.stderr)
                folder = project / "bin/Release/net11.0"
                hashes = {f: hashlib.sha256((folder / f).read_bytes()).hexdigest()
                          for f in ("Http11.dll", "Startup.dll")}
                with subprocess.Popen(["dotnet", folder / "Startup.dll"], stdout=subprocess.PIPE,
                                      text=True) as proc:
                    for line in proc.stdout:
                        print(json.dumps(dict(traced=traced, hashes=hashes, **json.loads(line))),
                              file=output, flush=True)
                    if proc.wait():
                        raise RuntimeError("probe failed, partial capture retained")


def replay(path):
    proofs = ["import Startup", "open Startup"]
    hashes = {}
    cases = [(arm, trial) for arm in (False, True) for trial in schedule()]
    # Preserve the exact #174 capture. A new capture missing registration
    # or publication events must not silently opt into the old checks.
    legacy = path.resolve() == HERE / "results.jsonl"
    with path.open() as source:
        for i, (line, (arm, trial)) in enumerate(zip(source, cases, strict=True)):
            row = json.loads(line)
            require(row["traced"] is arm and
                    (row["mode"], row["length"], row["trial"]) == trial, "wrong schedule")
            require(set(row["hashes"]) == {"Startup.dll", "Http11.dll"} and
                    all(re.fullmatch("[0-9a-f]{64}", h) for h in row["hashes"].values()), "invalid hash")
            require(hashes.setdefault(arm, row["hashes"]) == row["hashes"], "build changed")
            r = check(row, arm, legacy=legacy)
            print(json.dumps(dict(traced=arm, **r)))
            mode, length, _ = trial
            if mode == "immediate":
                mode = "inlineAll" if r["inline"] and r["atB"] == length else "ordinary"
            proofs.append(f"theorem row{i} : Observed .{mode} {length} {r['atB']} "
                          f"{r['atReturn']} {length} {int(mode != 'stop')} := by decide")
            if mode != "stop":
                proofs.append(f"def order{i} := compatible row{i} (by decide)")
    require(hashes[False]["Http11.dll"] != hashes[True]["Http11.dll"], "missing private build")
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Startup.lean", tmp)
        Path(tmp, "Rows.lean").write_text("\n".join(proofs) + "\n")
        env = dict(os.environ, LEAN_PATH=tmp)
        for name in ("Startup", "Rows"):
            subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                           cwd=tmp, env=env, check=True, stdout=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    mode.add_argument("--live", action="store_true", help="check fresh schedules in a temporary directory")
    args = parser.parse_args()
    if args.live:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "startup.jsonl"
            capture(path)
            replay(path)
    elif args.keep:
        capture(args.keep)
        replay(args.keep)
    else:
        replay(args.replay)
