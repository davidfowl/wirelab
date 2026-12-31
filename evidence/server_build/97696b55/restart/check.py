"""Check a failed bind and forced process loss on the archived private C# route."""
import argparse
import asyncio
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
from time import monotonic_ns

from bench.rollout.canary import trial as edge
from bench.soak import run
from bench.soak.origin import CONNECTIONS, WORKERS, admission, outcomes, proxied, recovery, sockets
from bench.soak.origin.trial import check_candidate
from evidence.server_build import trial
from . import peer

HERE = Path(__file__).resolve().parent
REVISION = "97696b5577fd0298012d3521e4e7ba100a55830c"
ORDER = ("held(1)", "bind_failed", "completed(1)", "held(2)", "lost",
         "failed(2)", "rebound", "completed(3)", "drained")


def trace(events, revision=REVISION):
    if tuple(e["mark"] for e in events) != ORDER:
        raise ValueError("missing or reordered restart events")
    ticks = [e["elapsed_ns"] for e in events]
    if any(type(t) is not int or t < 0 for t in ticks) or ticks != sorted(ticks):
        raise ValueError("invalid observation time")
    name = "RC8" if revision == REVISION else revision[:8]
    header = (f'trace "C# {name} origin restart"\n  from scenario 1 seed 0\n'
              '  observes held, bind_failed, completed, lost, failed, rebound, drained\n  expect holds\n')
    return header + "".join(f"  {event['mark']} {i}\n" for i, event in enumerate(events))


def check(row, expected):
    check_candidate(row, expected)
    pids = row["pids"]
    if (not isinstance(pids, list) or len(pids) != 3 or any(type(pid) is not int or pid <= 0 for pid in pids)
            or len(set(pids)) != 3):
        raise ValueError("expected three distinct process IDs")
    if any(type(row[key]) is not int for key in
           ("origin_port", "heap_limit", "log_rows", "bind_exit", "lost_exit", "drain_exit")):
        raise ValueError("expected integer observations")
    if row["checked_after"] is not True or row["heap_limit"] != run.HEAP_LIMIT:
        raise ValueError("archive or heap configuration")
    old, new = row["original"], row["replacement"]
    for listener in old, row["original_after_bind"], new:
        sockets.validate(listener)
        if listener["port"] != row["origin_port"]:
            raise ValueError("different nginx upstream")
    if old["inode"] == new["inode"]:
        raise ValueError("listener did not change owners")
    if not row["bind_exit"] or row["address_in_use"] is not True or row["original_after_bind"] != old:
        raise ValueError("failed bind did not preserve incumbent")
    if row["lost_exit"] != -signal.SIGKILL or row["drain_exit"] != 0:
        raise ValueError("incorrect process exits")
    if row["credit"] != [run.BUDGET - 2, run.BUDGET - 2, run.BUDGET, run.BUDGET]:
        raise ValueError("missing admission or recovery")
    totals = outcomes.validate("C#", row["outcomes"])
    # The replacement gets a credit query, one POST and a final credit query.
    if totals["Completed"] != 3 or sum(totals.values()) != 3:
        raise ValueError("unexpected activity after restart")
    lines = []
    for tag, response in zip((1, 2, 3), row["replies"], strict=True):
        peer.validate(response, tag, interrupted=tag == 2)
        status = response["status"]
        lines.append(f"{tag} POST /sum PASSED 127.0.0.1:{row['origin_port']} {status} {status}\n")
    if row["log_rows"] != 3 or row["attempt_log"] != "".join(lines):
        raise ValueError("missing, retried or different upstream attempt")
    return trace(row["events"], expected["candidate"]["revision"])


@contextmanager
def process(args, row):
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        row["pids"].append(child.pid)
        try:
            yield child
        finally:
            edge.stop(child)


async def credit(port, held):
    async with asyncio.timeout(2):
        while True:
            available = await recovery.credit(port)
            if available == run.BUDGET - (2 if held else 0):
                return available
            if not held or available != run.BUDGET:
                raise ValueError("unexpected upload credit")
            await asyncio.sleep(recovery.POLL_SECONDS)


def exercise(nginx, row):
    start = monotonic_ns()

    def mark(name):
        row["events"].append(dict(mark=name, elapsed_ns=monotonic_ns() - start))

    port = edge.free_port()
    args = admission.command("C#", port, WORKERS, run.BUDGET, CONNECTIONS) + ["--outcomes"]
    with proxied.recorded_edge(nginx, port, row) as (proxy, _, _):
        with process(args, row) as old:
            edge.wait_ready(old, port)
            row["original"] = sockets.snapshot(old.pid, port)["listener"]
            with closing(peer.start(proxy, 1)) as first:
                row["credit"].append(asyncio.run(credit(port, True)))
                mark("held(1)")
                with process(args, row) as conflict:
                    # Keep stdin open. Closing it requests graceful stop and
                    # could let the challenger exit without trying to bind.
                    row["bind_exit"] = conflict.wait(timeout=5)
                    row["address_in_use"] = b"Address already in use" in conflict.stderr.read()
                row["original_after_bind"] = sockets.snapshot(old.pid, port)["listener"]
                if not row["bind_exit"] or not row["address_in_use"]:
                    raise ValueError("expected occupied listener")
                mark("bind_failed")
                row["replies"].append(peer.finish(first, 1))
                mark("completed(1)")
            with closing(peer.start(proxy, 2)) as interrupted:
                row["credit"].append(asyncio.run(credit(port, True)))
                mark("held(2)")
                old.kill()
                row["lost_exit"] = old.wait(timeout=5)
                mark("lost")
                row["replies"].append(peer.finish(interrupted, 2, interrupted=True))
                mark("failed(2)")

        with process(args, row) as new:
            edge.wait_ready(new, port)
            row["replacement"] = sockets.snapshot(new.pid, port)["listener"]
            row["credit"].append(asyncio.run(credit(port, False)))
            mark("rebound")
            with closing(peer.start(proxy, 3)) as fresh:
                row["replies"].append(peer.finish(fresh, 3))
                mark("completed(3)")
            row["credit"].append(asyncio.run(credit(port, False)))
            output, _ = new.communicate(timeout=5)
            row["drain_exit"] = new.returncode
            row["outcomes"] = outcomes.parse("C#", output)
            mark("drained")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("archive", "nginx", "output", "trace"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--records", type=Path, default=HERE.parent)
    parser.add_argument("--revision", default=REVISION)
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.environ["DOTNET_GCHeapHardLimit"] = hex(run.HEAP_LIMIT)
    expected = trial.selected(args.records, args.archive, args.revision, "dotnet", "left")
    check_candidate(dict(expected, collect_outcomes=True), expected)
    row = dict(expected, heap_limit=run.HEAP_LIMIT, checked_after=False, events=[], pids=[], credit=[], replies=[])
    with args.output.open("x") as out:
        try:
            with trial.staged(expected, args.records, args.archive, args.nginx) as verify:
                verify()
                exercise(args.nginx, row)
                row["checked_after"] = verify() == expected
            text = check(row, expected)
            with args.trace.open("x") as stream:
                stream.write(text)
        finally:
            print(json.dumps(row, indent=2), file=out)


if __name__ == "__main__":
    main()
