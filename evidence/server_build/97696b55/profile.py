"""Run the private nginx routes and a direct slot check on a verified load archive."""
import argparse
import asyncio
import json
from pathlib import Path

from bench.soak import paced, run
from bench.soak.origin import WORKERS, admission, proxied, settings, slots
from bench.soak.origin.trial import check_candidate
from evidence.server_build import trial
from evidence.server_build.edge import SERVERS

# One byte past the first 16 KiB write in each of the three handlers.
DOWNLOAD = 16_385
UPLOADS = [*run.UPLOADS, (run.BIG, run.BIG_SUM)]


def check_drain(row, expected):
    totals = row["outcomes"]
    if totals["Completed"] != expected or sum(totals.values()) != expected:
        raise ValueError("unexpected exchange outcomes")
    if row["free"] != run.BUDGET:
        raise ValueError("missing upload credit")


async def requests(port, row):
    # RFC 9112 §9.3. Each successor checks the boundary of the previous
    # reply. nginx opens a fresh origin connection for each request.
    peer = proxied.Peer(port)
    try:
        await asyncio.wait_for(peer.open(), paced.EXCHANGE_TIMEOUT)
        writer = peer.writer
        for data, total in UPLOADS:
            for chunked in (False, True):
                peer.ordinal = 2 * len(row["uploads"])
                async with asyncio.timeout(paced.EXCHANGE_TIMEOUT):
                    await peer.upload(data, total, chunked)
                    peer.ordinal += 1
                    token = b"?after=%d" % peer.ordinal
                    await peer.get(b"/echo" + token, token)
                    if peer.writer is not writer:
                        raise ValueError("changed downstream connection")
                row["uploads"].append(dict(size=len(data), checksum=total,
                                           framing="chunked" if chunked else "fixed",
                                           successor=token.decode()))
        peer.ordinal += 1
        async with asyncio.timeout(paced.EXCHANGE_TIMEOUT):
            await peer.get(b"/bytes/%d" % DOWNLOAD, run.PATTERN[:DOWNLOAD])
        if peer.writer is not writer:
            raise ValueError("changed downstream connection")
        row.update(download=DOWNLOAD, downstream_connections=1)
    finally:
        peer.close()


def check_attempts(row):
    # Exactly one origin attempt per request, no retry or local reply.
    wanted = ["POST /sum", "GET /echo"] * (2 * len(UPLOADS)) + [f"GET /bytes/{DOWNLOAD}"]
    expected = "".join(f'{n} {request} PASSED 127.0.0.1:{row["origin_port"]} 200 200\n'
                       for n, request in enumerate(wanted))
    if row["attempt_log"] != expected or row["log_rows"] != len(wanted):
        raise ValueError("nginx attempt mismatch")


def exercise(name, nginx, report):
    limit = report["connections"]
    row = report["edge"] = dict(uploads=[], outcomes={}, drained=False)
    with admission.origin_server(name, WORKERS, run.BUDGET, connections=limit, totals=row["outcomes"]) as (port, _):
        with proxied.recorded_edge(nginx, port, row) as (downstream, _, _):
            asyncio.run(requests(downstream, row))
        check_attempts(row)
        row["free"] = int(asyncio.run(asyncio.wait_for(run.ask(port, b"/free"), paced.EXCHANGE_TIMEOUT)))
    row["drained"] = True
    check_drain(row, row["log_rows"] + 1)  # One direct credit query.

    # Direct on a fresh process. The edge limit is smaller than the
    # connection limit and 100 from nginx cannot confirm admission.
    row = report["direct_waiter"] = dict(outcomes={}, drained=False)
    with admission.origin_server(name, WORKERS, run.BUDGET, connections=limit, totals=row["outcomes"]) as (port, _):
        asyncio.run(asyncio.wait_for(slots.check(port, limit, limit, row), paced.EXCHANGE_TIMEOUT))
    row["drained"] = True
    check_drain(row, limit + 2)  # Held uploads, one waiter and one credit query.
    if row["admitted"] != limit or row["finished"] != limit:
        raise ValueError("incomplete slot schedule")
    if not slots.met_deadline(row):
        raise ValueError("one-second waiter deadline missed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=SERVERS, required=True)
    parser.add_argument("--nginx", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--root", choices=trial.ROOTS, default="left")
    args = parser.parse_args()
    expected = trial.selected(args.records, args.archive, args.revision, args.language, args.root)
    check_candidate(dict(expected, collect_outcomes=True), expected)
    name = expected["server"]
    report = dict(**expected, **settings(name), passed=False)
    with args.output.open("x") as out:
        try:
            with trial.staged(expected, args.records, args.archive, args.nginx) as verify:
                verify()
                try:
                    exercise(name, args.nginx, report)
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
