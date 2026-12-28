"""Witness a successor actually taking a guest, using one staged arrival burst."""
from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
from tempfile import TemporaryFile
from time import monotonic_ns
from unittest.mock import patch

from . import floating, relay
from ..queue_full import Client, batch, hosted, request, require, response
from ..switch_build import change

PIN = "c5e3a9442bbea51ea821db693111f81c930fc677f2f5616a0692f014f617b343"
PEERS = 192


def marked(src):
    text = relay.workers(src)
    for start in ("priv fn help_here<", "priv fn helper<", "pub fn listen_four<"):
        line, = (line for line in text.splitlines() if line.startswith(start))
        text = change(text, line, change(line, " needs { ", " needs { std.sys.Stdio, "))
    # One extra field travels with the hint in this instrumented store only.
    # Preserve the room and budget, and remember whether a helper sent it.
    text = change(text, "RelayHint { part: u64, budget: u64 }",
                  "RelayHint { part: u64, budget: u64, parent: u64 }")
    text = change(text, "part: u64, count: u64) {", "part: u64, count: u64, parent: u64) {")
    text = change(text, "RelayHint { part, budget: count }", "RelayHint { part, budget: count, parent }")
    text = change(text, "offer_relay(hints, part, count)", "offer_relay(hints, part, count, 0)")
    text = change(text, "relay_budget(hint.budget, left))", "relay_budget(hint.budget, left), hint.budget)")
    for task in ("help_here", "helper"):
        name = f"priv fn {task}<H: ?Discard + Handler + std.Shareable>("
        text = change(text, name, name + "worker: u64, ")
    for worker, task in enumerate("pqrs"):
        text = change(text, f"let {task} = fork {{ helper(a,", f"let {task} = fork {{ helper({worker}, a,")
    for room in "abcd":
        text = change(text, f"help_here(hint, hints, {room},", f"help_here(worker, hint, hints, {room},")
    prefix, rest = text.split("priv fn help_here<")
    here, tail = rest.split("priv fn helper<")
    visit = "        visit_guest(listener, options, app, control, budget, move guest)"
    here = change(here, visit, """        let slot = guest.place
        let part = hint.part
        let remaining = hint.budget
        let parent = hint.parent
        let start = std.sys.Clock.now()
""" + visit + r"""
        let finish = std.sys.Clock.now()
        std.sys.Stdio.write_out("$worker $part $slot $parent $remaining $attempt $start $finish\n") ?? ()""")
    return prefix + "priv fn help_here<" + here + "priv fn helper<" + tail


def build(binary):
    host, workers = floating.host, floating.workers

    def wrap(src):
        return change(host(src), "group: view std.sync.Shared<wire.Directory>) needs { ",
                      "group: view std.sync.Shared<wire.Directory>) needs { std.sys.Stdio, ")

    with patch.object(floating, "workers", lambda src: marked(workers(src))), patch.object(floating, "host", wrap):
        floating.build.build(binary.resolve(), guarded=True, floating=True)


def exercise(binary, *, observe=None):
    with TemporaryFile() as log, hosted(binary, 4, 512, output=log) as (proc, port), ExitStack() as stack:
        clients = []
        for i in range(PEERS):
            peer = stack.enter_context(Client(port))
            path, body = b"/item-%d" % i, bytes([i])
            peer.peer.sendall(request(b"PUT", path, b"Content-Length: 1\r\n") + body)
            batch.keep(response(peer.reader, 201, b""))
            clients.append((peer, request(b"GET", path), body))
        # Stage just one burst. Stop only the subprocess we created.
        # Exclude setup and subsequent reuses from the helper counts.
        proc.send_signal(signal.SIGSTOP)
        try:
            pid, status = os.waitpid(proc.pid, os.WUNTRACED)
            require(pid == proc.pid and os.WIFSTOPPED(status), "staging")
            if observe is not None:
                observe("stopped", proc)
            start = monotonic_ns()
            for peer, get, _ in clients:
                peer.peer.sendall(get)
        finally:
            proc.send_signal(signal.SIGCONT)
        for peer, _, body in clients:
            batch.keep(response(peer.reader, 200, body))
        end = monotonic_ns()
        for peer, get, body in clients:
            peer.peer.sendall(get)
            batch.keep(response(peer.reader, 200, body))
        require(proc.poll() is None, "exit")
        if observe is not None:
            observe("after", proc)
        log.seek(0)
        return dict(window=[start, end], peers=PEERS, checked=3 * PEERS, marks=log.read().decode().splitlines())


def capture(path, binary):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs")
    require(sha256(binary.read_bytes()).hexdigest() == PIN, "binary")
    with path.open("x") as out:
        row = dict(server=PIN)
        try:
            row.update(exercise(binary))
        except (OSError, ValueError, RuntimeError, AssertionError) as exc:
            row.update(failure=repr(exc))
        print(json.dumps(row), file=out)
    require(sha256(binary.read_bytes()).hexdigest() == PIN, "binary changed")


def replay(row):
    require("failure" not in row and row["server"] == PIN, "capture")
    require(row["peers"] == PEERS and row["checked"] == 3 * PEERS, "replies")
    left, right = row["window"]
    require(0 < left < right, "window")
    seen, last, intervals = set(), {}, []
    helped = children = 0
    for fields in sorted((list(map(int, line.split())) for line in row["marks"]), key=lambda f: f[-2]):
        worker, room, seat, parent, budget, attempt, start, end = fields
        require(0 <= worker < 4 and 0 <= room < 4 and 0 <= seat < 128, "location")
        require(1 <= budget <= 4 and (parent == 0 or budget < parent <= 4), "budget")
        require(0 <= attempt < 8 and 0 < start < end, "visit")
        for key in (worker, (room, seat)):
            require(start >= last.get(key, 0), "overlap")
            last[key] = end
        if left <= start and end <= right:
            seen.add(worker)
            intervals.extend(((start, 1), (end, -1)))
            helped += 1
            children += int(parent > 0)
    live = peak = 0
    for _, change_in_helpers in sorted(intervals):
        live += change_in_helpers
        peak = max(peak, live)
    print("workers", sorted(seen), "visits", helped, "from successor hints", children, "peak", peak)
    # This witness only checks consumption. Overlap is a separate result.
    return int(children == 0)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.build:
        build(args.path)
    else:
        if args.capture:
            capture(args.path, args.capture.resolve())
        raise SystemExit(replay(json.loads(args.path.read_text())))
