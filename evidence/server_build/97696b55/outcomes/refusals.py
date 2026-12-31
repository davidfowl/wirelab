"""Distinguish a local nginx 503 from one counted by the archived origin."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from bench.rollout.canary.trial import edge
from bench.soak import paced, run
from bench.soak.origin import WORKERS, admission, capacity, settings
from bench.soak.origin.trial import check_candidate
from evidence.server_build import check, trial
from evidence.server_build.edge import SERVERS


def counts(row, completed, overloaded):
    # admission.origin_server has already checked the names and nonnegative counts.
    totals = row["outcomes"]
    if (totals["Completed"] != completed or totals["Overloaded"] != overloaded
            or sum(totals.values()) != completed + overloaded):
        raise ValueError("origin outcomes do not match requests")


async def local(origin, port, log, row):
    # Only /free uses the direct port in capacity.sequence. Count every
    # real reply, including polls while a reservation or refund is pending.
    head = run.Peer.head

    async def counted(peer):
        reply = await head(peer)
        if peer.port == origin:
            row["credit_gets"] += 1
        return reply

    row.update(checked=0, gets=[], credit_gets=0)
    with patch.object(run.Peer, "head", counted):
        await capacity.sequence(origin, port, log, row)
    text = log.read_text()
    row["proxy"] = capacity.check_log(text, origin)
    row["log_rows"] = text.count("\n")
    row["refusal"] = text.splitlines()[0].split(" ", 1)[1]
    if row["checked"] != capacity.LIMIT or row["credit_gets"] < len(row["free"]):
        raise ValueError("incomplete edge schedule")


async def upstream(origin, port, log, row):
    # A chunked request reserves the largest allowed body before the
    # origin sends 100. Keep every request unfinished until the busy POST.
    count, remainder = divmod(run.BUDGET, run.LARGEST)
    if remainder or not 0 < count < row["connections"] - 1:
        raise ValueError("need whole reservations and two spare connections")
    holders = [run.Peer(origin) for _ in range(count)]
    observer = run.Peer(origin)
    data = admission.HOLDER
    row.update(holders=count, reserved_each=run.LARGEST, busy=[], fresh=[])

    async def credit(expected):
        await observer.get(b"/free", str(expected).encode())
        row["free"].append(expected)

    async def hold(peer):
        await admission.begin(peer, b"Transfer-Encoding: chunked", [])
        peer.writer.write(b"%x\r\n" % len(data) + data[:1])
        await peer.writer.drain()

    async def finish(peer):
        peer.writer.write(data[1:] + b"\r\n0\r\n\r\n")
        await admission.finish(peer, data, 200, [])

    try:
        await credit(run.BUDGET)
        await asyncio.gather(*(hold(peer) for peer in holders))
        await credit(0)
        await admission.proxied(port, 503, row["busy"])
        await credit(0)
        await asyncio.gather(*(finish(peer) for peer in holders))
        await credit(run.BUDGET)
        await admission.proxied(port, 200, row["fresh"])
        await credit(run.BUDGET)
        await capacity.logged(log, 2)
        row["proxy"] = admission.attempts(log, origin)
        admission.check_attempts(row["proxy"])
    finally:
        observer.close()
        for peer in holders:
            peer.close()


def exercise(report, nginx, revision):
    for sequence, path in ((local, capacity.TEMPLATE), (upstream, admission.TEMPLATE)):
        source = subprocess.check_output(["git", "show", f"{revision}:{path.relative_to(check.ROOT)}"])
        if path.read_bytes() != source:
            raise ValueError("nginx template differs from candidate")
        row = report[sequence.__name__] = dict(template=sha256(source).hexdigest(),
            connections=report["connections"], outcomes={}, free=[], drained=False)
        with admission.origin_server(report["server"], WORKERS, run.BUDGET,
                                     connections=row["connections"], totals=row["outcomes"]) as (origin, _):
            with edge(nginx, origin, template=source.decode()) as (port, _, log):
                asyncio.run(asyncio.wait_for(sequence(origin, port, log, row), paced.EXCHANGE_TIMEOUT))
        row["drained"] = True
        if sequence is local:
            counts(row, capacity.LIMIT + 1 + row["credit_gets"], 0)
        else:
            counts(row, row["holders"] + 1 + len(row["free"]), 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=SERVERS, required=True)
    parser.add_argument("--nginx", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--records", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    selected = trial.selected(args.records, args.archive, args.revision, args.language, "left")
    check_candidate(dict(selected, collect_outcomes=True), selected)
    report = dict(server=selected["server"], **settings(selected["server"]), nginx=selected["nginx"],
                  candidate=selected["candidate"], passed=False)
    with args.output.open("x") as out:
        try:
            with trial.staged(selected, args.records, args.archive, args.nginx) as verify:
                verify()
                try:
                    exercise(report, args.nginx, args.revision)
                finally:
                    verify()
                    report["checked_after"] = True
            report["passed"] = True
        except Exception as exc:
            report["error"] = type(exc).__name__
            raise
        finally:
            print(json.dumps(report, indent=2), file=out)


if __name__ == "__main__":
    main()
