"""Count Linux socket calls on warmed store connections. No latency or CPU claims."""
import argparse
import json
from pathlib import Path
import re
import subprocess

from bench.csharp.cpu.calls import count_calls
from bench.csharp.cpu.run import line
from bench.deployment.run import fingerprints, launch
from bench.scale.active.run import processes, summarize
from bench.scale.idle.report import require
from bench.scale.run import store

CLIENTS, WAVES = 32, 20
ORDER = ("lazy", "direct", "direct", "lazy")
COUNTERS = ("recvfrom", "sendto", "epoll_wait")
HERE = Path(__file__).resolve().parent


def watched(pid):
    # SocketWatch.Open registers In | Hangup | Edge (0x80002019).
    # Check the warmed set directly. Names of .NET threads can be absent
    # from /proc. Only the count survives this check.
    for info in Path(f"/proc/{pid}/fdinfo").iterdir():
        try:
            entries = info.read_text().splitlines()
        except FileNotFoundError:
            continue
        flags = [int(row.split()[3], 16) for row in entries if row.startswith("tfd:")]
        if len(flags) == CLIENTS and all(mask == 0x80002019 for mask in flags):
            return CLIENTS
    raise RuntimeError("expected all warm sockets on one Linux watch")


def trial(root):
    with launch(root, "shared") as (proc, port, pids):
        store(port, bytes(range(3)))
        command = [root / "active", str(port), str(CLIENTS), str(WAVES)]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
            try:
                require(line(client) == "ready", "client warmup failed")
                registered = watched(proc.pid)
                # Attach only after all warmup responses. The client holds
                # every socket open until its stdin closes after detach.
                with count_calls(pids) as counts:
                    client.stdin.write("go\n")
                    client.stdin.flush()
                    require(line(client) == "done", "incomplete request waves")
                trace = json.loads(client.stdout.readline())
                client.stdin.close()
                require(client.wait(timeout=10) == 0, "client failed")
            finally:
                if client.poll() is None:
                    client.kill()
        require(proc.poll() is None and sorted(processes(proc.pid)) == pids, "store changed")
        checked = summarize(trace, CLIENTS, WAVES)["checked"]
        return dict(clients=CLIENTS, waves=WAVES, checked=checked, registered=registered,
                    calls={key: counts[key] for key in COUNTERS})


def capture(lazy, direct):
    require(__debug__, "the PUT check requires assertions")
    roots = dict(lazy=lazy, direct=direct)
    ids = {name: fingerprints(path) for name, path in roots.items()}
    rows = []
    for name in ORDER:
        identity = ids[name]
        rows.append(dict(server=name, library=identity["jit/Http11.dll"], app=identity["jit/Store.dll"],
                         client=identity["active"], **trial(roots[name])))
    require(ids == {name: fingerprints(path) for name, path in roots.items()}, "builds changed")
    return rows


def check(rows):
    identities = {}
    for name, row in zip(ORDER, rows, strict=True):
        require(row["server"] == name, "wrong paired order")
        identity = tuple(row[key] for key in ("client", "library", "app"))
        require(all(re.fullmatch("[0-9a-f]{64}", value) for value in identity), "missing fingerprint")
        require(identities.setdefault(name, identity) == identity, "repeat used a different build")
        require((row["clients"], row["registered"], row["waves"], row["checked"]) ==
                (CLIENTS, CLIENTS, WAVES, CLIENTS * WAVES), "incomplete traffic")
        require(set(row["calls"]) == set(COUNTERS), "wrong syscall set")
        for key, (calls, errors) in row["calls"].items():
            require(type(calls) is int and type(errors) is int and 0 <= errors <= calls, "invalid counts")
            # One request per connection in flight. Check the actual count
            # rather than presupposing that the direct version saves a call.
            require(calls - errors >= (1 if key == "epoll_wait" else row["checked"]), "missing calls")
    require(identities["lazy"][0] == identities["direct"][0], "different load drivers")
    require(identities["lazy"][1] != identities["direct"][1], "same library on both paths")


def report(rows):
    check(rows)
    print("server checked", *COUNTERS, "per GET, including unsuccessful calls")
    for row in rows:
        n = row["checked"]
        print(row["server"], n, *(round(row["calls"][key][0] / n, 4) for key in COUNTERS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("LAZY", "DIRECT"))
    parser.add_argument("--file", type=Path, default=HERE / "calls.jsonl")
    args = parser.parse_args()
    if args.capture:
        samples = capture(*(root.resolve() for root in args.capture))
        check(samples)
        with args.file.open("x") as output:
            for sample in samples:
                print(json.dumps(sample, separators=(",", ":")), file=output)
    with args.file.open() as source:
        report([json.loads(row) for row in source])
