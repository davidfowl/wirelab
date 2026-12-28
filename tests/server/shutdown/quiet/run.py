"""Check shutdown progress with quiet peers that do or do not return FIN (#338)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import resource
import select
import time

from tests.library.outcomes import ADAPTERS, GET, Server, read_ok


class TimedServer(Server):
    def next(self):
        line = super().next()
        if line.startswith("stopped "):
            self.report = time.monotonic_ns()
        if line == "Cancelled":
            self.cancel = time.monotonic_ns()
        return line


def sockets(pid):
    result = set()
    for path in Path(f"/proc/{pid}/fd").glob("*"):
        try:
            target = str(path.readlink())
        except (FileNotFoundError, PermissionError):
            continue  # A descriptor or the process can disappear during the walk. A dying process refuses everyone but root.
        if target.startswith("socket:"):
            result.add(target)
    return result


def observe(peers, pid, quiet, close):
    for peer in peers:
        if peer.recv(1):
            raise AssertionError("unexpected bytes after GET")
        if close:
            peer.close()
    eof = time.monotonic_ns()
    while sockets(pid) & quiet:
        if time.monotonic_ns() - eof > 3_000_000_000:
            raise AssertionError("still holding quiet sockets")
        time.sleep(.004)
    return eof, time.monotonic_ns()


def cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def trial(adapter, grace, mode):
    before = cpu()
    with ExitStack() as stack:
        server = stack.enter_context(TimedServer([str(adapter), "--outcomes"], workers=2, grace=grace))
        pid = server.child.pid
        baseline = sockets(pid)
        peers = []
        for _ in range(8):
            peer = stack.enter_context(server.connect(GET % b"/ok"))
            read_ok(peer)
            server.expect("Completed")
            peers.append(peer)
        time.sleep(.300)
        quiet = sockets(pid) - baseline
        if len(quiet) != len(peers) or select.select(peers, [], [], 0)[0]:
            raise AssertionError("expected eight quiet connections")
        if mode == "hold":
            stack.enter_context(server.connect(GET % b"/hold"))
            server.expect("entered")
        # Observe the report independently of the socket walk. stop() also
        # requires exact outcome totals, end of output and a successful exit.
        with ThreadPoolExecutor(1) as pool:
            observed = pool.submit(observe, peers, pid, quiet, mode == "close")
            start = time.monotonic_ns()
            if mode == "hold":
                server.stop("TimedOut", "Cancelled")
            else:
                server.stop("Drained")
            eof, retired = observed.result()

        def ms(stamp):
            return round((stamp - start) / 1e6, 3)

        row = dict(mode=mode, grace_ms=grace, eof_ms=ms(eof), retired_ms=ms(retired),
                   report_ms=ms(server.report), cpu_ms=round((cpu() - before) * 1000, 3))
        if mode == "hold":
            row["cancel_ms"] = ms(server.cancel)
        return row


def passes(row):
    grace = row["grace_ms"]
    if not (0 <= row["eof_ms"] <= row["retired_ms"] < grace / 2 and row["cpu_ms"] < grace / 2):
        return False
    if row["mode"] == "hold":
        return grace - 5 <= row["cancel_ms"] <= row["report_ms"] < grace + 250
    return 0 <= row["report_ms"] < grace / 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path, nargs="?", default=Path(ADAPTERS["Native Rattle"][0]))
    args = parser.parse_args()
    digest = hashlib.sha256(args.adapter.read_bytes()).hexdigest()
    failed = False
    for grace in (500, 1000, 2000):
        for mode in ("open", "close", "hold"):
            row = trial(args.adapter.resolve(), grace, mode)
            print(json.dumps(dict(sha256=digest, **row, passed=passes(row))), flush=True)
            failed |= not passes(row)
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
