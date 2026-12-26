"""Pass one nonblocking Linux listener between two native Blood processes."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from resource import RUSAGE_CHILDREN, getrusage
from select import select
import signal
import socket
import subprocess
from time import monotonic_ns, sleep

from bench.rollout.first_request.live import pending
from bench.rollout.overlap.run import Host, Peer, WAIT, timeout
from bench.rollout.receipts.replay import require


class Blood(Host):
    def __init__(self, stack, binary, listener, who, interval, hold=False):
        self.who = who
        fd = listener.fileno()
        command = [binary, str(fd), who, str(interval)]
        if hold:
            command.append("hold")
        self.proc = stack.enter_context(subprocess.Popen(
            command, pass_fds=(fd,), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
        stack.callback(self.abort)
        self.expect("ready")

    def command(self, word, reply):
        self.send(word)
        self.expect(reply)


# -1 selects the original shutdown control. Zero must fail at setup.
PREPARE_MS = 5000
EXPIRY_MS = 150
CASES = {"direct": -1, "direct-overlap": -1, "unprepared": -1, "explicit": PREPARE_MS,
         "expiry": EXPIRY_MS, "idle": EXPIRY_MS, "overlap": PREPARE_MS,
         "pipeline": PREPARE_MS, "spare": PREPARE_MS, "race": PREPARE_MS, "invalid": 0}


def child_cpu_ms():
    cpu = getrusage(RUSAGE_CHILDREN)
    return 1000 * (cpu.ru_utime + cpu.ru_stime)


def exercise(binary, case):
    cpu_start = child_cpu_ms()
    interval = CASES[case]
    spare = case in ("spare", "race")
    hold = spare or case == "pipeline"
    clients, handlers, times, rss = {}, {}, {}, {}
    events = {1: [None] * 5}

    def mark(name):
        times[name] = monotonic_ns()

    def finish(host, expected, state="drained"):
        result = host.finish(state)
        require(result == {"handlers": expected}, f"{host.who}: unexpected result {result}")
        handlers[host.who] = result["handlers"]
        mark(host.who + "_exit")

    def request(i):
        peer = Peer(stack, address)
        peer.send(i, events, monotonic_ns())
        return peer

    def no_reply(peer):
        try:
            require(not peer.stream.read(1), "unexpected reply to incomplete head")
            clients[1] = "eof"
        except ConnectionResetError:
            clients[1] = "reset"
        mark("closed")
        finish(old, 0)

    def reply(peer, i, who):
        peer.read(i, who, events)
        mark(f"reply_{i}")
        clients[i] = who
        if i == 1:
            # Keep the client write side open until the server ends the reply.
            require(not peer.stream.read(1), "extra response on old connection")
        peer.close()

    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        address = listener.getsockname()
        old = Blood(stack, binary, listener, "o", interval, hold)
        new = Blood(stack, binary, listener, "n", -1)
        if case == "invalid":
            queued = request(3)
            mark("signal")
            old.send("go")
            finish(old, 0, "invalid")
        else:
            first = Peer(stack, address)
            if hold:
                first.send(1, events, monotonic_ns())
                if case == "pipeline":
                    first.send(5, events, monotonic_ns())
            elif case != "idle":
                first.sock.sendall(b"GET /1 HTTP/1.1\r\nHost: a\r\nConnection: close\r\n")
            require(pending(listener) == 1, "missing first connection")
            old.command("go" if spare else "go 1", "go")
            if hold:
                old.command("held", "entered")
            while pending(listener):
                sleep(.001)
            if not spare:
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
                if case == "spare":
                    queued = request(3)
                if case in ("explicit", "pipeline"):
                    old.command("prepare", "prepared")
                    old.command("stop", "stopping")
                elif case in ("expiry", "idle"):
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
        reply(queued, 5 if raced else 3, "n")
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
        elif hold:
            # In the pipeline case this repeats an earlier stop. In both
            # spare-slot cases B has already answered while A is preparing.
            old.command("stop", "stopping")
            old.command("release", "released")
            reply(first, 1, "o")
            finish(old, 1 + int(raced))
            if case == "pipeline":
                clients[5] = "suppressed"
        new.command("stop", "stopping")
        finish(new, 1)
        require(pending(listener) == 0, "left a client in the queue")

    elapsed = {k: (v - times["signal"]) / 1e6 for k, v in times.items()}
    print(json.dumps(dict(case=case, preparation_ms=interval, clients=clients, rss_kib=rss,
                          children_cpu_ms=round(child_cpu_ms() - cpu_start, 3),
                          handlers=handlers, ms_from_signal=elapsed)), flush=True)
    if case in ("expiry", "idle"):
        # Allow one millisecond of timer quantization and one second for
        # scheduling. The measured interval includes the control pipe.
        require(interval - 1 <= elapsed["first_ready"] <= elapsed["draining"] <= interval + 1000,
                "unexpected preparation expiry")
    elif interval == PREPARE_MS:
        require(elapsed["o_exit"] < interval, "old process waited out preparation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--blocks", type=int, default=1, help="reverse order on alternate blocks")
    args = parser.parse_args()
    if args.blocks < 1:
        parser.error("expected positive block count")
    signal.signal(signal.SIGALRM, timeout)
    for block in range(args.blocks):
        for case in CASES if block % 2 == 0 else reversed(CASES):
            signal.alarm(3 * WAIT)
            try:
                exercise(args.binary.resolve(strict=True), case)
            finally:
                signal.alarm(0)
