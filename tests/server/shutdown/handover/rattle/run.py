"""Pass one nonblocking Linux listener between two native Rattle processes."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import os
from select import select
import signal
import socket
import subprocess
from time import monotonic_ns, sleep

from ..blood.run import Blood, Peer, WAIT, child_cpu_ms, pending, require, timeout
from .replay import CASES, REPEAT_MS, check, order


class Activation(Blood):
    def __init__(self, stack, binary, listener, who, interval, hold=False):
        self.who = who
        fd = listener.fileno()
        command = [binary, str(fd), "handover", who, str(interval)]
        if hold:
            command.append("hold")
        self.proc = stack.enter_context(subprocess.Popen(
            command, pass_fds=(fd,), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
        stack.callback(self.abort)
        self.expect("ready")


def exercise(binary, case):
    cpu_start = child_cpu_ms()
    interval = CASES[case]
    spare = case in ("spare", "race")
    hold = spare or case in ("pipeline", "held-expiry", "tight")
    clients, handlers, times, rss = {}, {}, {}, {}
    events = {1: [None] * 5}

    def mark(name):
        times[name] = monotonic_ns()

    def finish(host, expected, state="drained"):
        result = host.finish(state)
        require(result == {"handlers": expected}, f"{host.who}: unexpected result {result}")
        handlers[host.who] = result["handlers"]
        mark(host.who + "_exit")

    def request(i, close=False):
        peer = Peer(stack, address)
        if close:
            peer.sock.sendall(f"GET /{i} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
            events[i] = [None] * 5
        else:
            peer.send(i, events, monotonic_ns())
        return peer

    def accepted():
        while pending(listener):
            sleep(.001)

    def no_reply(peer, key=1):
        try:
            require(not peer.stream.read(1), "unexpected reply to incomplete head")
            clients[key] = "eof"
        except ConnectionResetError:
            clients[key] = "reset"
        mark("closed")
        finish(old, int(key == "partial") * 2)

    def reply(peer, i, who):
        peer.read(i, who, events)
        mark(f"reply_{i}")
        clients[i] = who
        if i == 1 or (case == "tight" and i == 3):
            # Keep the client write side open until the server ends the reply.
            require(not peer.stream.read(1), "extra response on old connection")
        peer.close()

    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        address = listener.getsockname()
        old = Activation(stack, binary, listener, "o", interval, hold)
        new = Activation(stack, binary, listener, "n", -1)
        if case == "invalid":
            queued = request(3)
            mark("signal")
            old.send("go")
            finish(old, 0, "invalid")
        else:
            first = request(1, close=case == "tight") if hold else Peer(stack, address)
            if hold:
                if case == "pipeline":
                    first.send(5, events, monotonic_ns())
            elif case != "idle":
                first.sock.sendall(b"GET /1 HTTP/1.1\r\nHost: a\r\nConnection: close\r\n")
            require(pending(listener) == 1, "missing first connection")
            old.command("tight" if case == "tight" else "go" if spare else "go 1", "go")
            if hold:
                old.command("held", "entered")
            accepted()
            if case == "tight":
                # Occupy both slots, then let A accept /3 without a free slot.
                partial = Peer(stack, address)
                partial.sock.sendall(b"GET /partial HTTP/1.1\r\nHost: a\r\n")
                accepted()
                sleep(.05)
                waiting = request(3, close=True)
                accepted()
            elif not spare and case != "idle":
                if not hold:
                    sleep(.05)  # Give the worker time to park the first fragment.
                queued = request(3)
                require(pending(listener) == 1, "second peer did not queue")

            rss["o"] = old.rss()
            mark("signal")
            if case in ("direct", "direct-overlap"):
                old.command("stop", "stopping")
            elif case == "unprepared":
                old.command("prepare", "unprepared")
                old.expect("stopping")
            else:
                old.send("prepare")
                if case == "race":
                    queued = request(3)
                old.expect("prepared")
                mark("prepared")
                # A queued peer before preparation could displace an idle client.
                if case in ("spare", "idle", "tight"):
                    queued = request(5 if case == "tight" else 3)
                if case in ("explicit", "pipeline"):
                    old.command("prepare", "prepared")
                    old.command("stop", "stopping")
                if case == "repeat":
                    require(not select([first.sock, old.proc.stdout], [], [], REPEAT_MS / 1000)[0],
                            "premature close before repeat")
                    mark("repeat")
                    old.command("prepare", "prepared")
                if case == "held-expiry":
                    old.command("expire", "stopping")
                    mark("draining")
                elif case in ("expiry", "idle", "repeat"):
                    # Observer only. The host waits for the library to enter drain.
                    old.send("expire")
                    # Watching the control pipe alone would miss a peer closed
                    # immediately by prepare while the host waited for expiry.
                    ready, _, _ = select([first.sock, old.proc.stdout], [], [], WAIT)
                    require(ready, "neither peer nor control pipe became readable")
                    mark("first_ready")
                    old.expect("stopping")

            if not (hold or case == "overlap"):
                mark("draining")
                if case != "direct-overlap":
                    no_reply(first)

        # Only racing accepts may already belong to A. After preparation
        # no worker may take another connection, even with spare capacity.
        raced = case == "race" and pending(listener) == 0
        if raced:
            reply(queued, 3, "o")
            queued = request(5)
        require(pending(listener) == 1, "lost queued client before replacement")
        mark("permit")
        new.command("go 1", "go")
        reply(queued, 5 if raced or case == "tight" else 3, "n")
        mark("replacement_done")
        rss["n"] = new.rss()

        if case in ("direct-overlap", "overlap"):
            # Identical client order. Only the old server's shutdown
            # policy changes. It may have closed before the final send.
            mark("complete_head")
            try:
                first.sock.sendall(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                if case == "overlap":
                    raise
            if case == "overlap":
                reply(first, 1, "o")
                old.command("expire", "stopping")
                finish(old, 1)
            else:
                no_reply(first)
        elif case == "tight":
            require(not select([partial.sock, waiting.sock], [], [], 0)[0], "premature slot release")
            mark("resume")
            old.command("resume", "released")
            reply(first, 1, "o")
            reply(waiting, 3, "o")
            old.command("stop", "stopping")
            mark("draining")
            no_reply(partial, "partial")
        elif hold:
            if case == "held-expiry":
                mark("release")
            else:
                old.command("stop", "stopping")
            old.command("release", "released")
            reply(first, 1, "o")
            finish(old, 1 + int(raced))
            if case == "pipeline":
                clients[5] = "suppressed"
        new.command("stop", "stopping")
        finish(new, 1)
        require(pending(listener) == 0 and not os.get_blocking(listener.fileno()), "changed listener")

    elapsed = {k: (v - times["signal"]) / 1e6 for k, v in times.items()}
    row = dict(case=case, preparation_ms=interval, clients={str(k): v for k, v in clients.items()},
               handlers=handlers, rss_kib=rss, children_cpu_ms=round(child_cpu_ms() - cpu_start, 3),
               ms_from_signal=elapsed)
    print(json.dumps(row), flush=True)
    check(row, case)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--blocks", type=int, default=1, help="reverse order on alternate blocks")
    parser.add_argument("--case", choices=CASES)
    args = parser.parse_args()
    if args.blocks < 1:
        parser.error("expected positive block count")
    signal.signal(signal.SIGALRM, timeout)
    for block in range(args.blocks):
        for case in [args.case] if args.case else order(block):
            signal.alarm(3 * WAIT)
            try:
                exercise(args.binary.resolve(strict=True), case)
            finally:
                signal.alarm(0)
