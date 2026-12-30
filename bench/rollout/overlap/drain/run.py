"""Rebind one loopback port while a POST and two large replies drain."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "conformance"))
import shutdown as kit

GRACE_MS = 5000  # Same budget as shutdown.write.finish
WINDOW = 32768   # Same SO_RCVBUF request as the portable writer schedules
DRAINED = "stopped Drained 0"


def binary(path):
    files = [path]
    if path.suffix == ".dll":
        files.append(path.with_name("Http11.dll"))
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in files}


def resources(proc):
    root = Path("/proc") / str(proc.pid)
    fields = dict(line.split(":", 1) for line in (root / "status").read_text().splitlines())
    return dict(rssKiB=int(fields["VmRSS"].split()[0]), threads=int(fields["Threads"]),
                descriptors=len(list((root / "fd").iterdir())))


def launch(stack, path, port):
    command = ["dotnet", path] if path.suffix == ".dll" else [path]
    command.extend(["--shutdown", str(port), str(GRACE_MS)])
    proc = stack.enter_context(kit.child(command, port, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, bufsize=0))
    stack.enter_context(proc.stdin)
    kit.observe(proc, "ready")
    return proc


def peer(stack, address, *, small=False):
    sock = stack.enter_context(socket.socket())
    sock.settimeout(kit.TIMEOUT)
    if small:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, WINDOW)
    sock.connect(address)
    return sock, stack.enter_context(sock.makefile("rb", buffering=0))


def probe(stack, address, expected):
    sock, reader = peer(stack, address)
    sock.sendall(kit.fetch(b"/probe"))
    kit.reply(reader, dict(status=200, length=len(expected), data=expected))
    return reader


def restart(stack, proc, address):
    kit.signal(proc, "restart")
    kit.observe(proc, "ready")
    reader = probe(stack, address, "new")
    kit.signal(proc, "stop")
    kit.expect_eof(reader, "restart EOF")
    kit.observe(proc, DRAINED)
    kit.equal(proc.wait(timeout=kit.TIMEOUT), 0, "adapter exit")
    kit.equal(proc.stdout.read(1), b"", "extra events")


def exercise(stack, current, previous, report):
    with socket.socket() as reserve:
        reserve.bind((kit.HOST, 0))
        address = reserve.getsockname()
    mark = report["events"].append
    active = launch(stack, current, address[1])
    sockets = dict(ready=kit.sockets(active.pid))
    upload, reader = peer(stack, address)
    kit.pause(active, upload, reader, "continue")
    mark("grant")
    writers = []
    for number in (1, 2):
        sock, body = peer(stack, address, small=True)
        kit.pause(active, sock, body, "write", number)
        writers.append((sock, body, "write"))
        mark(f"blocked({number})")
    sockets["paused"] = kit.sockets(active.pid)
    report["beforeStopQueued"] = kit.send_queues(writers)

    start = time.monotonic()
    kit.signal(active, "stop")
    kit.observe(active, "draining")
    draining = time.monotonic() - start
    mark("draining")
    try:
        with socket.create_connection(address, kit.TIMEOUT):
            raise ValueError("listener still accepting")
    except ConnectionRefusedError:
        mark("refused")

    # No connection retries. Include the second process's cold start in grace.
    replacement = launch(stack, previous, address[1])
    mark("bound")
    fresh = probe(stack, address, "ok")
    mark("answered")
    report["firstGetMs"] = (time.monotonic() - start) * 1000
    report["overlap"] = dict(current=resources(active), previous=resources(replacement))
    report["afterGetQueued"] = kit.send_queues(writers)
    kit.check_grace([upload], active.stdout, 0, "before withheld body")
    kit.signal(active, "release")
    kit.finish(upload, reader, "continue", False)
    mark("uploaded")

    for number in (2, 1):
        # Leave the first writer blocked until the second has delivered
        # its whole reply AND the producer has independently reported success.
        body = writers[number - 1][1]
        count, eof = kit.read_writer(body, number, False, start, GRACE_MS, draining)
        line = kit.control_line(active, f"written {number}")
        report["writers"].append(dict(id=number, bytes=count, eofMs=eof, host=line.decode("ascii")))
        kit.equal(line, f"written {number}".encode(), "producer report")
        mark(f"written({number})")
    kit.observe(active, DRAINED)
    elapsed = time.monotonic() - start
    report["stopMs"] = elapsed * 1000
    mark("drained")
    if elapsed > GRACE_MS / 1000 + kit.STOP_SLACK:
        raise TimeoutError("shutdown exceeded grace and observation allowance")
    sockets["stopped"] = kit.sockets(active.pid)
    report["sockets"] = kit.socket_report(sockets)

    kit.signal(replacement, "stop")
    kit.observe(replacement, "draining")
    kit.signal(replacement, "release")
    kit.expect_eof(fresh, "replacement idle EOF")
    kit.observe(replacement, DRAINED)
    restart(stack, replacement, address)
    restart(stack, active, address)
    report["restarts"] = 2


def run(current, previous):
    report = dict(current=binary(current), previous=binary(previous), graceMs=GRACE_MS,
                  events=[], writers=[])
    try:
        with ExitStack() as stack:
            exercise(stack, current, previous, report)
        kit.equal(binary(current), report["current"], "current hashes")
        kit.equal(binary(previous), report["previous"], "previous hashes")
    except Exception as error:
        report["failure"] = type(error).__name__
        if isinstance(error, kit.ShortWrite):
            report["shortWrite"] = error.observation
        print(json.dumps(report), flush=True)
        raise
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("current", type=Path)
    parser.add_argument("previous", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.current, args.previous)))
