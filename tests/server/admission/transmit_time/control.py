"""Place a 130 ms pause on either side of one loopback TCP transmission."""
import socket
import time

from tests.library.idle_slots import GET, IDLE_MS
from ..receive_stamps.stamps import clock, offsets
from . import tx

MS = 1_000_000
HOLD = 130 * MS
CASES = ("unheld", "before-send", "after-send")
now = time.monotonic_ns


def _exchange(listener, case):
    # A fresh connection gives the one outstanding write byte IDs 0 through 36.
    with socket.create_connection(listener.getsockname(), timeout=5) as peer:
        server, _ = listener.accept()
        with server:
            server.settimeout(5)
            tx.enable(peer)
            before = clock()
            start = now()
            if case == "before-send":
                time.sleep(HOLD / 1e9)
            send = now()
            peer.sendall(GET)
            returned = now()
            if case == "after-send":
                time.sleep(HOLD / 1e9)
            post = now()
            # Keep both verification and error-queue work outside the timed window.
            with server.makefile("rb") as stream:
                request = stream.read(len(GET))
            drainStart = now()
            stamps = tx.drain(peer)
            drainEnd = now()
            after = clock()
            return dict(case=case, before=before, start=start, send=send, returned=returned,
                        post=post, request=request.decode("ascii"), drainStart=drainStart,
                        drainEnd=drainEnd, stamps=stamps, after=after)


def capture():
    with socket.socket() as listener:
        listener.settimeout(5)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        return [_exchange(listener, case) for case in CASES]


def check(rows):
    if not isinstance(rows, list) or len(rows) != len(CASES):
        raise ValueError("expected all three transmit controls")
    for case, row in zip(CASES, rows, strict=True):
        if row["case"] != case or row["request"] != GET.decode("ascii") or len(GET) != 37:
            raise ValueError("wrong control or request")
        stamps = row["stamps"]
        if (not isinstance(stamps, list) or len(stamps) != 1 or
                not isinstance(stamps[0], list) or len(stamps[0]) != 2):
            raise ValueError("expected exactly one transmit timestamp")
        ident, wall = stamps[0]
        if type(ident) is not int or ident != len(GET) - 1 or type(wall) is not int or wall < 0:
            raise ValueError("invalid final byte ID or wall timestamp")
        before, after = row["before"], row["after"]
        off_lo, off_hi = offsets(before, after)
        marks = [row[k] for k in ("start", "send", "returned", "post", "drainStart", "drainEnd")]
        if any(type(t) is not int or t < 0 for t in marks) or marks != sorted(marks):
            raise ValueError("invalid control timeline")
        start, send, returned, post, drain_start, drain_end = marks
        if before[2] > start or drain_end > after[0]:
            raise ValueError("clock samples do not bracket control")
        # Require the full clock interval inside the observed call. Do not assume
        # that software transmission in general precedes sendall's return.
        lo, hi = wall - off_hi, wall - off_lo
        if not send <= lo <= hi <= returned:
            raise ValueError("inconclusive: transmit interval outside send markers")
        threshold = IDLE_MS * MS
        if case == "before-send":
            ok = send - start >= HOLD and lo - start >= threshold and post - lo < threshold
        elif case == "after-send":
            ok = post - returned >= HOLD and post - hi >= threshold and hi - start < threshold
        else:
            ok = post - start < threshold
        if not ok:
            raise ValueError(f"inconclusive: {case} did not isolate the {IDLE_MS} ms crossing")
        print(f"{case}: start to TX [{(lo-start)/MS:.4f}, {(hi-start)/MS:.4f}] ms, "
              f"TX to post [{(post-hi)/MS:.4f}, {(post-lo)/MS:.4f}] ms, "
              f"drain after post {(drain_end-drain_start)/MS:.4f} ms")
