"""Measure the client-visible idle close and a separate reuse race (#131)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import select
import socket
from time import monotonic_ns

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, response
from tests.library.deadlines import CONNECT_SECONDS, HEADER_SECONDS

GET = b"GET / HTTP/1.1\r\nHost: a\r\n\r\n"


def wait_for_idle_close(peer, due, row):
    # A descheduled observer can report EOF late. A *negative* readiness
    # check bounds how long EOF was still unavailable on the client socket.
    # Timestamp before probing so preemption cannot inflate the lower bound.
    remaining = max(0, (due - monotonic_ns()) / 1e9)
    if select.select([peer], [], [], remaining)[0]:
        return
    while True:
        before = monotonic_ns()
        if select.select([peer], [], [], 0)[0]:
            return
        row["last_unreadable_ms"] = round((before - due) / 1e6, 3)
        if before >= due + HEADER_SECONDS * 10**9:
            raise TimeoutError("no idle close within two header budgets")
        if select.select([peer], [], [], 0.005)[0]:
            return


def measure(port, offset_ms, row):
    with socket.create_connection(("127.0.0.1", port), CONNECT_SECONDS) as peer, peer.makefile("rb") as reader:
        sent = monotonic_ns()
        peer.sendall(GET)
        fields = response(reader, 200, HELLO)
        received = monotonic_ns()
        assert "close" not in fields.get("Connection", "").lower(), "first reply disallowed reuse"
        row["first_reply_ms"] = round((received - sent) / 1e6, 3)
        due = received + HEADER_SECONDS * 10**9
        peer.settimeout(2 * HEADER_SECONDS)

        # RFC 9112 §9.5 allows asynchronous close. Keep the observation of
        # a silent connection separate from a request that wakes the reader.
        if offset_ms is not None:
            remaining = (due + offset_ms * 10**6 - monotonic_ns()) / 1e9
            select.select([peer], [], [], max(0, remaining))
            if not select.select([peer], [], [], 0)[0]:
                # Readability can change between this check and the send.
                send = monotonic_ns()
                row["send_offset_ms"] = round((send - due) / 1e6, 3)
                peer.sendall(GET)
                completed = monotonic_ns()
                row["send_done_offset_ms"] = round((completed - due) / 1e6, 3)
                if offset_ms < 0:
                    # The service could start its idle timer before we ran
                    # to receive the first reply. Use the earlier send as
                    # the conservative origin for this positive control.
                    assert completed < sent + HEADER_SECONDS * 10**9, (
                        "inconclusive: client missed the predeadline control")
                if peer.recv(1, socket.MSG_PEEK):
                    response(reader, 200, HELLO)
                    row["result"] = "second reply"
                    return
                row["result"] = "EOF without second reply"
            else:
                row["result"] = "EOF before reuse"
        else:
            wait_for_idle_close(peer, due, row)
            row["result"] = "idle EOF"

        assert reader.read(1) == b"", "unexpected bytes after reply"
        eof = monotonic_ns()
        row["eof_offset_ms"] = round((eof - due) / 1e6, 3)
        # Keep the original idle gate from deadlines.py for passive observations.
        if offset_ms is None:
            idle = (eof - received) / 1e9
            assert HEADER_SECONDS - 0.5 <= idle < HEADER_SECONDS * 1.35, idle


def trial(language, index, offset_ms):
    row = dict(server=language, trial=index, idle_ms=HEADER_SECONDS * 1000, target_offset_ms=offset_ms)
    try:
        measure(EXAMPLES[language][1], offset_ms, row)
        if offset_ms is not None and offset_ms < 0:
            assert row["result"] == "second reply", f"predeadline GET got {row['result']}"
    except (AssertionError, OSError) as exc:
        row.update(result="error", error=repr(exc))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=4, help="passive trials per server")
    parser.add_argument("--reuse", action="store_true", help="also attempt a GET at -2000, +20, +60 and +100 ms")
    args = parser.parse_args()
    if args.runs < 1 or not __debug__:
        parser.error("require assertions and at least one passive trial")

    failed = False
    offsets = [None] * args.runs
    if args.reuse:
        # A server that simply drops every reused request must fail too.
        offsets.extend([-2000, 20, 60, 100])
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=len(EXAMPLES)) as pool:
        for cmd, port in EXAMPLES.values():
            stack.enter_context(server([*cmd, str(port)], port))
        for index, offset in enumerate(offsets, 1):
            batch = [pool.submit(trial, name, index, offset) for name in EXAMPLES]
            for future in batch:
                row = future.result()
                print(json.dumps(row), flush=True)
                failed |= row["result"] == "error"
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
