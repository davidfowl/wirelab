"""Run existing socket observations against a supplied C adapter."""
from pathlib import Path
import socket
import sys

from conformance import continue_pipeline
from tests.interop import server
from tests.framing import transfer_checks
from tests.library import cve_public, early_refusal, handlers, large_replies, targets
from tests.streaming import handoff_checks
from tests.library import admission, isolation, separation, teardown, upgrade_required
from tests.library import address_limit, deadlines, slow_heads, slow_bodies, slow_replies
from tests.library import boundaries, chunk_metadata, legacy, rfc9112
from tests.library import consumers, framing_edges, idle_slots, quiet_connections


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def rfc_checks(binary, addr):
    handlers.APPS["c"] = ([binary, "--stream"], addr)
    legacy.check("c")
    handlers.APPS["c"] = ([binary, "--targets"], addr)
    rfc9112.SWITCH_PORTS["c"] = addr
    rfc9112.check("c")


def example_checks(binary, addr):
    example = Path(binary).with_name("example")
    assert {"/health", "fixture/1"} <= separation.markers(Path(binary))
    assert not separation.markers(example)
    address = ("127.0.0.1", addr)
    for command, contract in (([binary, "--direct"], "fixture"), ([str(example)], "hello")):
        with server([*command, str(addr)], addr):
            count = continue_pipeline.check(address, contract)
            print("c", contract, count, "echo and reuse schedules passed", flush=True)
    consumers.EXAMPLES["c"] = ([str(example)], addr)
    consumers.check("c")


def peer_checks(binary, addr):
    address = ("127.0.0.1", addr)
    consumers.EXAMPLES["c"] = ([binary], addr)
    teardown.check("c")
    with server([binary, "--admission", str(addr)], addr):
        for _ in range(32):
            admission.compete(address)
        admission.paused_writer(address)
    print("c admission: 32 overlapping pairs and a paused writer", flush=True)
    for held in (1, 4, 511):
        for _ in range(3):
            with server([binary, str(addr)], addr):
                isolation.probe(address, held)
    with server([binary, str(addr)], addr):
        isolation.capacity(address, 512)
    with server([binary, str(addr)], addr):
        idle_slots.idle(addr, 512, False)
    print("c isolated idle peers, replaced an idle slot and waited at 512 uploads", flush=True)


def stored_checks(binary, addr):
    slow_replies.STORES["c"] = ([binary, "--replies"], addr)
    slow_replies.check("c")
    with server([binary, "--replies", str(addr)], addr):
        isolation.shared(("127.0.0.1", addr))
    print("c shared updates during idle keep-alive and paused PUT", flush=True)


def upgrade_checks(binary, addr):
    handlers.APPS["c"] = ([binary], addr)
    upgrade_required.check("c")


def scale_checks(binary, addr, tsan):
    from bench.scale.run import store

    for workers in (1, 4, 8):
        args = [] if workers == 8 else [str(workers)]
        with server([binary, "--scale", str(addr), "512", *args], addr) as proc:
            store(addr, b"abc")
            threads = list(Path(f"/proc/{proc.pid}/task").iterdir())
            assert len(threads) == workers + 1 + tsan, (args, threads)


def main(binary):
    if not __debug__:
        raise RuntimeError("socket observations require assertions")
    addr = port()
    example_checks(binary, addr)
    peer_checks(binary, addr)
    upgrade_checks(binary, addr)
    scale_checks(binary, addr, sys.argv[2:] == ["thread"])
    with server([binary, "--handoff", str(addr)], addr):
        handoff_checks.request_cases(addr)
    with server([binary, "--direct", str(addr)], addr):
        transfer_checks.listener(addr)
    cve_public.check("c")
    rfc_checks(binary, addr)
    targets.APPS["c"] = ([binary, "--targets"], addr)
    handlers.check("c")
    targets.check("c")
    early_refusal.check("c")
    address_limit.check("c")
    deadlines.check("c")
    boundaries.check("c")
    chunk_metadata.check("c", [str(Path(binary).with_name("upload-test")), "--metadata"])
    slow_heads.check("c")
    slow_bodies.check("c")
    stored_checks(binary, addr)
    large_replies.check("c")
    framing_edges.check("c")
    quiet_connections.OTHERS[addr] = 2 if sys.argv[2:] == ["thread"] else 1  # TSan helper
    with server([binary, str(addr)], addr) as proc:
        for test in (quiet_connections.many, quiet_connections.last_worker,
                     quiet_connections.next_request):
            print(test(proc, addr), flush=True)
        # C retains the original connection quota (#333, #350).
        print(quiet_connections.quota(proc, addr, limit=100), flush=True)
        peers = quiet_connections.occupy(addr, 16)
        try:
            with quiet_connections.connect(addr) as probe:
                quiet_connections.get(probe, 1)
            quiet_connections.release(peers)
        finally:
            quiet_connections.close(peers)
        print("16 incomplete requests on 8 workers left a probe runnable", flush=True)
    consumers.EXAMPLES["c"] = ([binary, "--small"], addr)
    idle_slots.SLOTS["c"] = 8
    idle_slots.check("c")


if __name__ == "__main__":
    main(str(Path(sys.argv[1]).resolve()))
