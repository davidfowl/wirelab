"""Measure a ninth client's wait on a fresh eight-slot listener, with all eight uploads granted."""
from contextlib import ExitStack
from select import select
from socket import SHUT_WR, create_connection
from time import monotonic_ns

from conformance.run import HOST, TIMEOUT, equal, reply

SLOTS = 8
SECOND = 1_000_000_000
UPLOAD = (b"POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 1\r\n"
          b"Expect: 100-continue\r\nConnection: close\r\n\r\n")
GET = b"GET / HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n"


def measure(port: int, hold_ms: int = 200, after_grants=None) -> dict:
    """Record both #303 clocks without modifying the original experiment.

    Each 100 Continue witnesses a grant. Assume each granted upload owns
    a slot until its final byte arrives. Only the first can finish before
    the waiting GET. No server instrumentation observes accept or release.

    queue_wait_us runs from sending the GET to attempting that final byte.
    This measures an interval behind the owners, including client scheduling.
    service_upper_us charges everything from that attempt to a verified GET,
    rounding up. total_us starts before connecting. The other intervals round
    down. Compare both clocks to one second before rounding. Any early data,
    missing grant, failed reply or missing EOF invalidates the run.
    """
    with ExitStack() as stack:
        def request(head):
            peer = stack.enter_context(create_connection((HOST, port), TIMEOUT))
            # Keep any bytes after a grant visible to select.
            reader = stack.enter_context(peer.makefile("rb", buffering=0))
            peer.sendall(head)
            return peer, reader

        owners = []
        for i in range(SLOTS):
            peer, reader = request(UPLOAD)
            reply(reader, {"status": 100})
            owners.append((peer, reader, bytes([65 + i])))

        # The memory exercise publishes only after the last upload was granted.
        expected = 200 if after_grants is None else after_grants()
        start = monotonic_ns()
        waiter, result = request(GET)
        sent = monotonic_ns()
        waiter.shutdown(SHUT_WR)
        peers = [waiter, *(peer for peer, _, _ in owners)]
        ready, _, _ = select(peers, [], [], hold_ms / 1000)
        if ready:
            raise ValueError("waiter or owner readable before the first release attempt")

        first, _, byte = owners[0]
        attempt = monotonic_ns()
        first.sendall(byte)
        # A silent owner can hold the slot for the whole staged close
        # (spec/TEARDOWN.md). Tell the server it has all our input.
        first.shutdown(SHUT_WR)
        if expected == 503:
            reply(result, {"status": 503, "length": 0, "fields": {"connection": "close"}}, b"")
        else:
            reply(result, {"status": 200, "length": 2}, b"ok")
        verified = monotonic_ns()

        for peer, _, byte in owners[1:]:
            peer.sendall(byte)
            peer.shutdown(SHUT_WR)
        for _, reader, byte in owners:
            reply(reader, {"status": 200, "length": 1}, byte)
            equal(reader.read(1), b"", "owner EOF")
        equal(result.read(1), b"", "waiter EOF")

    return dict(owners=len(owners), hold_ms=hold_ms, connect_send_us=(sent - start) // 1000,
                queue_wait_us=(attempt - sent) // 1000, service_upper_us=(verified - attempt + 999) // 1000,
                total_us=(verified - start) // 1000, total_miss=verified - start >= SECOND,
                service_miss=verified - attempt >= SECOND)
