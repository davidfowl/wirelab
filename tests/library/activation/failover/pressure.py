"""Linux listener replacement while a full queue and an admitted POST outlive the primary."""
import argparse
from contextlib import ExitStack
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import select
import socket
import struct
import subprocess
import sys
from time import monotonic_ns

from .run import EXIT, api, check_queue, reset_before_rebind

PINS = ("3e615d4928e672c2aed5ab064e3624296250b955", "b7f7df0ba56d297b7c35d3a9a63f1eb151d2556a")
FILES = ("blood", "csharp/Activation.dll", "csharp/Http11.dll", "csharp/Activation.runtimeconfig.json",
         "activation", "activation.verdict")
BACKLOG = 1
QUEUED = 2
OBSERVE_MS = 100
SYN_SENT = 2  # Linux TCP state in the first byte of TCP_INFO.


def require(condition, why):
    if not condition:
        raise ValueError(why)


def build_pair(records=None):
    """Take expected identities from the server runs, never from the trial being checked."""
    if records is None:
        return dict.fromkeys(PINS)  # The original pair predates the server build records.
    languages = ("dotnet", "blood", "rattle")
    pair = {}
    for folder in records:
        kits = [json.loads((Path(folder) / f"{name}.json").read_bytes())
                for name in languages]
        revision = kits[0]["revision"]
        require(re.fullmatch("[0-9a-f]{40}", revision), "expected full Git revision")
        for name, kit in zip(languages, kits, strict=True):
            require(kit["language"] == name and kit["revision"] == revision and kit["roots"] == 2
                    and kit["serverChecks"] == kits[0]["serverChecks"], "mixed server build records")
        digest = kits[0]["files"]["Http11.dll"]
        require(re.fullmatch("[0-9a-f]{64}", digest), "expected library digest")
        pair[revision] = digest
    require(len({rev[:8] for rev in pair}) == len(pair) == 2, "need two distinct build directories")
    return pair


def check_library(files, expected):
    if expected is not None:
        require(files["csharp/Http11.dll"] == expected, "different Http11.dll from server suite")


def primary(listener_fd, commands, reports):
    listener = socket.socket(fileno=listener_fd)
    require(sys.stdin.buffer.read(1) == b"S", "missing stop request")
    check_queue(listener, QUEUED)
    require(os.write(commands, b"stop\n") == 5, "short control write")
    with os.fdopen(reports, "rb", buffering=0) as worker:
        require(worker.readline(32) == b"draining\n", "A did not enter drain")
    check_queue(listener, QUEUED)
    os._exit(EXIT)


def overflow(listener):
    # Linux reports the current and configured accept queue counts in
    # tcpi_unacked and tcpi_sacked. Check the actual queue, not backlog+1
    # as a portable rule. No HTTP request goes on this extra socket.
    info = listener.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 32)
    depth, limit = struct.unpack_from("=II", info, 24)
    require((depth, limit) == (QUEUED, BACKLOG), "unexpected queue depth or limit")
    with socket.socket() as extra:
        extra.setblocking(False)
        start = monotonic_ns()
        require(extra.connect_ex(listener.getsockname()) == errno.EINPROGRESS, "extra connect did not wait")
        _, ready, errors = select.select([], [extra], [extra], OBSERVE_MS / 1000)
        waited = monotonic_ns() - start
        state = extra.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 1)[0]
        require(not ready and not errors and state == SYN_SENT, "extra connect left SYN_SENT")
        check_queue(listener, QUEUED)
        return dict(depth=depth, limit=limit, state=state, wait_ns=waited)


def trial(first, second, retain):
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0), backlog=BACKLOG))
        listener.setblocking(False)
        identity = os.fstat(listener.fileno()).st_ino
        address = listener.getsockname()
        old = api.Worker(stack, listener, first, "A")
        # The test parent reaps both processes. Only the primary controls
        # A's stop and reads its draining acknowledgement.
        fds = listener.fileno(), old.child.stdin.fileno(), old.child.stdout.fileno()
        supervisor = stack.enter_context(subprocess.Popen(
            [sys.executable, "-B", "-m", __spec__.name, "--primary", *map(str, fds)],
            stdin=subprocess.PIPE, pass_fds=fds))
        stack.callback(supervisor.kill)
        old.child.stdin.close()
        active = api.connect(stack, address, api.POST)
        require(api.read_exact(active, len(api.GRANT)) == api.GRANT, "missing 100 Continue")
        queued = [api.connect(stack, address, api.GET) for _ in range(QUEUED)]
        full = overflow(listener)
        if not retain:
            listener.close()
        start = monotonic_ns()
        supervisor.stdin.write(b"S")
        supervisor.stdin.flush()
        require(supervisor.wait(timeout=api.WAIT) == EXIT, "primary failed before acknowledging drain")
        gone = monotonic_ns()
        require(old.child.poll() is None and not select.select([active], [], [], 0)[0],
                "A did not hold the active POST through supervisor exit")
        if retain:
            check_queue(listener, QUEUED)

        active.sendall(b"abc")
        api.receive(active, b"Aabc")
        old.expect(b"drained\n")
        require(old.child.wait(timeout=api.WAIT) == 0 and not old.child.stdout.read(), "A failed to drain")
        drained = monotonic_ns()

        outcomes = []
        if not retain:
            outcomes = [reset_before_rebind(peer) for peer in queued]
            listener = stack.enter_context(socket.create_server(address, backlog=BACKLOG))
            listener.setblocking(False)
        same = os.fstat(listener.fileno()).st_ino == identity
        require(same == retain and listener.getsockname() == address, "wrong listener after recovery")
        pending = check_queue(listener, QUEUED if retain else 0)
        new = api.Worker(stack, listener, second, "B")
        ready = monotonic_ns()
        if retain:
            for peer in queued:
                api.receive(peer, b"B")
                outcomes.append("B")
        api.receive(api.connect(stack, address, api.GET), b"B")
        fresh = monotonic_ns()
        new.stop()
        new.joined()
        check_queue(listener, 0)
        api.supervisor_accept(stack, listener)
        return dict(full=full, primary=supervisor.returncode, post="Aabc", same=same, pending=pending,
                    queued=outcomes, fresh="B", stop_to_exit_ns=gone - start, drain_ns=drained - gone,
                    replace_ns=ready - drained, serve_ns=fresh - ready)


def adapters(root, pair):
    result, builds = {}, {}
    for revision, digest in pair.items():
        folder = root / revision[:8]
        require((folder / "revision").read_text().strip() == revision, "wrong revision")
        app = folder / "activation"
        require(app.read_bytes() == app.with_suffix(".verdict").read_bytes(), "native verdict mismatch")
        builds[revision] = {f: sha256((folder / f).read_bytes()).hexdigest() for f in FILES}
        check_library(builds[revision], digest)
        result[revision[:8]] = {
            "csharp": api.Probe(["dotnet", folder / "csharp/Activation.dll"]),
            "blood": api.Probe([folder / "blood"]),
            "rattle": api.Probe([app], native=True),
            "rattle-stream": api.Probe([app], native=True, stream=True),
        }
    return result, builds


def capture(root, log, rounds, records=None):
    pair = build_pair(records)
    require(records is None or rounds >= 2, "need both recovery orders")
    probes, builds = adapters(root, pair)
    revisions = tuple(probes)
    print(json.dumps(dict(kernel=platform.release(), arch=platform.machine(), rounds=rounds, builds=builds)),
          file=log, flush=True)
    for i in range(rounds):
        for old, new in (revisions, revisions[::-1]):
            for name, first in probes[old].items():
                for retain in ((True, False) if i % 2 == 0 else (False, True)):
                    row = dict(round=i + 1, old=old, new=new, server=name, retain=retain)
                    try:
                        row.update(trial(first, probes[new][name], retain))
                    except Exception as exc:
                        row["failure"] = type(exc).__name__
                        raise
                    finally:
                        print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    _, final = adapters(root, pair)
    require(final == builds, "binary changed during trials")
    if records is not None:
        # A file ending at the last reply may precede a failed final digest check.
        print(json.dumps({"after": final}), file=log, flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--primary"]:
        primary(*map(int, sys.argv[2:]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="output of pair.sh")
    parser.add_argument("--records", nargs=2, type=Path, metavar=("OLD", "NEW"))
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(args.rounds > 0, "expected positive rounds")
    with args.out.open("x") as log:
        capture(args.root.resolve(), log, args.rounds, args.records)
