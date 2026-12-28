"""Vary just the last owner's next byte. Keep the one-second grade."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
from select import select
import socket
from time import monotonic_ns, process_time_ns, sleep

from bench.library import memory, process_clock
from tests.interop import server
from tests.library import idle_slots as idle
from . import public, vacancy_gate
from ..gates import require

SECOND = 10**9
HOLD = 1_050_000_000
NEAR = 925_000_000
PINS = dict(blood="f6d29c9845e3f495f946b08dd6867ee1b8171eccdc86794c2c26f81e0a017b83",
            rattle="4e10bda318298ed4e0a5ac29b74c105a0326a236b8b17ce9bdfa30e5c964d8d1",
            csharp="8c48f24c845d096d7a9b0dc5edb44754bc3325f64181e2bb9b705963dd73f3f2",
            armed=vacancy_gate.ARMED)
DOTNET = {"Http11.dll": "2755828e3f80c8b57edb774dcb16e11b1feb40b60d51ec1f8f027701720631ef",
          "Example.runtimeconfig.json": "27ea569245f6e51a2e12e76a1ad32ca9b4f77620bc24cd7ab6df52b118c2fee3",
          "Example.deps.json": "65ef444aa238896d90996278a4b01c6736a2b5863226b62c0cb9b8378ca9d6f8"}


def plan(reverse):
    pairs = [(name, prefix) for name in PINS for prefix in (False, True)]
    return pairs[::-1] if reverse else pairs


def identify(paths):
    files = {path: PINS[name] for name, path in paths.items()}
    files[paths["rattle"].with_suffix(".verdict")] = PINS["rattle"]
    files.update({paths["csharp"].with_name(file): pin for file, pin in DOTNET.items()})
    require(len(files) == 8, "distinct inputs")
    for path, pin in files.items():
        require(sha256(path.read_bytes()).hexdigest() == pin, f"identity {path.name}")


def closing(fields):
    return any(item.strip().lower() == "close"
               for line in fields.get_all("Connection", []) for item in line.split(","))


def retire(peer, row):
    if row["prefix"]:
        row["announced"] = closing(peer.reply())
    require(peer.reader.read(1) == b"", "missing EOF")
    row["eof"] = monotonic_ns()
    if row.get("prompt"):
        peer.close()
        row["closed"] = monotonic_ns()


def trial(app, row):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    command = (["dotnet", str(app), str(port), "0"] if row["name"] == "csharp"
               else [str(app), str(port), "0", "8"])
    with server(command, port) as proc, ExitStack() as stack:
        clock = process_clock(proc.pid)
        sleep(idle.SETTLE)
        peers = [stack.enter_context(idle.Client(port)) for _ in range(8)]
        for i, p in enumerate(peers):
            data = idle.GET + (b"G" if i < 7 or row["prefix"] else b"")
            require(not closing(p.get(data)), "early close")
        row["filled"] = monotonic_ns()
        sleep(idle.SETTLE)
        owners = [p.peer for p in peers]
        require(not select(owners, [], [], 0)[0], "premature reply or EOF")
        drain = "prompt" in row
        hold = NEAR if drain else HOLD
        if drain:
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            pool.submit(monotonic_ns).result()
        cpu, client = clock(), process_time_ns()
        row["start"] = monotonic_ns()
        waiter = stack.enter_context(idle.Client(port))
        row["connected"] = monotonic_ns()
        waiter.peer.sendall(idle.GET)
        row["sent"] = monotonic_ns()
        if row["prefix"]:
            # Observe the waiter throughout the hold. Do not defer an
            # available reply until the client makes the deadline fail.
            while True:
                left = row["start"] + hold - monotonic_ns()
                ready = select(owners + [waiter.peer], [], [], max(left, 0) / SECOND)[0]
                if waiter.peer in ready:
                    waiter.reply()
                    row["early_verified"] = monotonic_ns()
                    raise ValueError("waiter served before first suffix")
                require(not ready, "owner readable before suffix")
                if left <= 0:
                    break
            row["suffix"] = monotonic_ns()
            peers[-1].peer.sendall(idle.GET[1:])
        if drain:
            retirement = pool.submit(retire, peers[-1], row)
        require(not closing(waiter.reply()), "waiter closing")
        row["verified"] = monotonic_ns()
        row.update(server_ns=clock()-cpu, client_ns=process_time_ns()-client,
                   passed=row["verified"] - row["start"] < idle.LIMIT * SECOND)
        if drain:
            retirement.result()
        else:
            retire(peers[-1], row)
        for p in peers[:-1]:
            require(not closing(p.get(idle.GET[1:])), "survivor closing")
            p.get()
        waiter.get()
        require(proc.poll() is None, "server exited")
        row.update(reused=8, replies=24 + int(row["prefix"]), peak_kib=memory(proc.pid, "status", "VmHWM"))


def capture(path, inputs, reverse, drain):
    paths = dict(zip(PINS, (p.resolve() for p in inputs), strict=True))
    identify(paths)
    with public.hosts(paths["armed"], PINS["armed"]) as apps, path.open("x") as stream:
        for name, prefix in plan(reverse):
            row = dict(name=name, prefix=prefix, sha256=PINS[name])
            if drain:
                row.update(prefix=True, prompt=prefix)
            try:
                trial(apps["4"] if name == "armed" else paths[name], row)
            except (ValueError, AssertionError, OSError, RuntimeError) as error:
                row.update(failure=repr(error))
            print(json.dumps(row), file=stream, flush=True)
            print(name, prefix, row.get("failure", row.get("passed")), flush=True)
    identify(paths)


def review(rows, reverse, drain):
    require(idle.LIMIT == 1 and idle.SETTLE == .3 and idle.GET[:1] == b"G", "fixture")
    for (name, variant), r in zip(plan(reverse), rows, strict=True):
        require("failure" not in r and "early_verified" not in r, "protocol")
        prefix = drain or variant
        if drain:
            require(r["prompt"] is variant, "close policy")
            if r["prompt"]:
                require(r["eof"] <= r["closed"], "close order")
            else:
                require("closed" not in r, "unexpected close")
        else:
            require("prompt" not in r and "closed" not in r and r["verified"] <= r["eof"], "schedule")
        require(r["name"] == name and r["prefix"] is prefix and r["sha256"] == PINS[name], "identity")
        require(r["reused"] == 8 and r["replies"] == 24 + int(prefix), "replies")
        require(r["filled"] + 300_000_000 <= r["start"] <= r["connected"] <= r["sent"]
                <= r["verified"], "order")
        if prefix:
            require(r["sent"] <= r["suffix"] <= min(r["verified"], r["eof"]) and
                    r["suffix"] - r["start"] >= (NEAR if drain else HOLD), "suffix")
            require(r["announced"] is True, "missing close announcement")
        else:
            require("suffix" not in r and "announced" not in r, "silent")
        require(min(r["server_ns"], r["client_ns"]) >= 0 and r["peak_kib"] > 0, "resources")
        require(r["passed"] is (r["verified"] - r["start"] < SECOND), "deadline")
    return int(any(not r["passed"] for r in rows))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=4, metavar=tuple(PINS))
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--drain", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse, args.drain)
    records = [json.loads(line) for line in args.path.read_text().splitlines()]
    result = review(records, args.reverse, args.drain)
    for r in records:
        print(r["name"], r.get("prompt", r["prefix"]), (r["verified"]-r["start"])/1e6, r["passed"])
    raise SystemExit(result)
