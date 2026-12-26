"""Linux listener failover after the serving worker drains and its supervisor exits."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import signal
import socket
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
api = SimpleNamespace(**runpy.run_path(str(ROOT / "evidence/check-listener-activation.py")))
EXIT = 73  # Only the explicit no-cleanup exit below qualifies.
# Linux UAPI tcp_info starts with eight flag bytes, then four u32s for
# rto, ato, snd_mss and rcv_mss. A listener reports its queue in tcpi_unacked.
INFO = struct.Struct("=8x16xI")


def check_queue(listener, expected):
    api.check_listener(listener)
    data = listener.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, INFO.size)
    count, = INFO.unpack(data)
    if count != expected:
        raise ValueError(f"expected {expected} unaccepted connection(s), got {count}")
    return count


def expect(channel, byte):
    actual = channel.recv(1)
    if actual != byte:
        raise ValueError(f"expected {byte!r} from controller, got {actual!r}")


def primary(fd, control, argv):
    listener = socket.socket(fileno=int(fd))
    channel = socket.socket(fileno=int(control))
    channel.settimeout(api.WAIT * 2)
    with ExitStack() as stack:
        worker = api.Worker(stack, listener, api.Probe(**json.loads(argv)), "A")
        check_queue(listener, 0)
        channel.sendall(b"R")
        expect(channel, b"S")
        check_queue(listener, 1)
        worker.stop()
        channel.sendall(b"D")
        worker.joined()
        check_queue(listener, 1)
    channel.sendall(b"J")
    expect(channel, b"X")
    check_queue(listener, 2)
    # No Worker remains. The kernel releases this process's listener copy.
    os._exit(EXIT)


def cleanup(proc):
    if proc.poll() is None:
        # This dedicated process group includes A if setup failed mid-drain.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.wait(timeout=api.WAIT)


def start(stack, listener, probe):
    ours, theirs = socket.socketpair()
    stack.enter_context(ours)
    ours.settimeout(api.WAIT * 2)
    with theirs:
        args = dict(command=list(map(str, probe.command)), native=probe.native, stream=probe.stream)
        fds = listener.fileno(), theirs.fileno()
        proc = subprocess.Popen([sys.executable, __file__, "--primary", *map(str, fds), json.dumps(args)],
                                pass_fds=fds, start_new_session=True)
    stack.callback(cleanup, proc)
    return proc, ours


def bind(stack, address):
    listener = stack.enter_context(socket.create_server(address, backlog=8))
    listener.setblocking(False)
    check_queue(listener, 0)
    return listener


def reset_before_rebind(peer):
    try:
        data = peer.recv(1)
    except ConnectionResetError:
        return "reset"
    raise ValueError(f"expected a reset with no reply bytes, got {data!r}")


def trial(probe, replacement, retain):
    with ExitStack() as stack:
        listener = bind(stack, ("127.0.0.1", 0))
        address = listener.getsockname()
        original = os.fstat(listener.fileno()).st_ino
        proc, channel = start(stack, listener, probe)
        if not retain:
            listener.close()  # Only the primary and its child own the listener.
        expect(channel, b"R")
        active = api.connect(stack, address, api.POST)
        if api.read_exact(active, len(api.GRANT)) != api.GRANT:
            raise ValueError("expected 100 Continue from A")
        queued = api.connect(stack, address, api.GET)
        channel.sendall(b"S")
        expect(channel, b"D")
        active.sendall(b"abc")
        api.receive(active, b"Aabc")
        expect(channel, b"J")
        gap = api.connect(stack, address, api.GET)
        channel.sendall(b"X")
        if proc.wait(timeout=api.WAIT) != EXIT:
            raise ValueError(f"unexpected primary exit {proc.returncode}")

        peers = queued, gap
        if not retain:
            outcomes = [reset_before_rebind(peer) for peer in peers]
            listener = bind(stack, address)
        current = os.fstat(listener.fileno()).st_ino
        if (current == original) != retain or listener.getsockname() != address:
            raise ValueError("listener identity disagrees with recovery mode")
        pending = check_queue(listener, 2 if retain else 0)
        new = api.Worker(stack, listener, replacement, "B")
        if retain:
            outcomes = []
            for peer in peers:
                api.receive(peer, b"B")
                outcomes.append("B")
        api.receive(api.connect(stack, address, api.GET), b"B")
        new.stop()
        new.joined()
        check_queue(listener, 0)
        api.supervisor_accept(stack, listener)
        return dict(mode="retain" if retain else "rebind", exit=proc.returncode, post="Aabc",
                    same_socket=current == original, pending=pending, queued=outcomes[0],
                    gap=outcomes[1], fresh="B")


def adapters(work, only, rattle):
    for name in ("csharp", "blood"):
        if only in (None, name):
            yield name, api.Probe(api.build(work / name, name))
    if rattle:
        app = rattle.resolve(strict=True)
        if app.read_bytes() != app.with_suffix(".verdict").read_bytes():
            raise ValueError("Rattle activation binary differs from native verdict")
        for stream in (False, True):
            yield "rattle-stream" if stream else "rattle", api.Probe([app], native=True, stream=stream)


def capture(probes, rounds, log):
    apps = dict(probes)
    builds = {}
    for name, probe in apps.items():
        binary = Path(probe.command[-1])
        files = [binary]
        if name == "csharp":
            files.append(binary.with_name("Http11.dll"))
        builds[name] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    header = dict(kernel=platform.release(), arch=platform.machine(), rounds=rounds, builds=builds)
    print(json.dumps(header), file=log, flush=True)
    for old, first in apps.items():
        for new, second in apps.items():
            for i in range(rounds):
                for retain in ((True, False) if i % 2 == 0 else (False, True)):
                    row = dict(old=old, new=new, trial=i + 1)
                    try:
                        row.update(trial(first, second, retain))
                    except Exception as exc:
                        row.update(mode="retain" if retain else "rebind", failure=repr(exc))
                        raise
                    finally:
                        print(json.dumps(row), file=log, flush=True)
            print(f"{old} -> {new}: {rounds} retained and {rounds} rebound listeners", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=["blood", "csharp", "rattle"])
    parser.add_argument("--rattle", type=Path, help="native activation path with adjacent .verdict")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--out", required=True, type=Path, help="new JSON lines file")
    args = parser.parse_args()
    if args.rounds < 1 or bool(args.rattle) != (args.only in (None, "rattle")):
        parser.error("use positive rounds and supply --rattle exactly when including Rattle")
    with tempfile.TemporaryDirectory() as work, args.out.open("x") as log:
        capture(adapters(Path(work), args.only, args.rattle), args.rounds, log)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--primary"]:
        primary(*sys.argv[2:])
    else:
        main()
