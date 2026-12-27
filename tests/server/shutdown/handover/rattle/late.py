"""Complete a head after preparation expires but before the keeper starts drain."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import shutil
import signal
import socket
from tempfile import TemporaryDirectory
from time import sleep

from evidence import rattle_probe as native
from .run import Activation, Peer, WAIT, pending, require, timeout


def instrument(source, control):
    # Wait on the condition variable, releasing the accept/admission mutex.
    # Only the supervisor can start actual stop while the keeper is paused.
    line = "                            let remaining = window.remaining();"
    source = native.replace(source, line, line + """
                            if remaining == 0 {
                                println!("elapsed");
                                drop(shared.changed.wait_while(state, |s| s.stopped.is_none()).unwrap());
                                continue;
                            }""")
    if control:
        source = native.replace(source, " || state.preparing.as_ref().is_some_and(|b| b.remaining() == 0)", "")
    return source


def exercise(binary, control):
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        old = Activation(stack, binary, listener, "o", 150)
        first = Peer(stack, listener.getsockname())
        first.sock.sendall(b"GET /1 HTTP/1.1\r\nHost: a\r\nConnection: close\r\n")
        require(pending(listener) == 1, "missing connection")
        old.command("go 1", "go")
        while pending(listener):
            sleep(.001)
        old.send("prepare")
        seen = {old.proc.stdout.readline().strip() for _ in range(2)}
        require(seen == {"prepared", "elapsed"}, f"did not reach expiry: {seen}")
        first.sock.sendall(b"\r\n")
        if control:
            first.read(1, "o", {1: [None] * 5})
        require(not first.stream.read(1), "unexpected reply bytes")
        first.close()
        old.command("stop", "stopping")
        counts = old.finish("drained")
        require(counts == {"handlers": int(control)}, f"unexpected dispatch: {counts}")
        print("expired before stop", "control" if control else "stock", counts, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="native Bazel execution root")
    parser.add_argument("--graph", type=Path, required=True, help="action graph including activation")
    args = parser.parse_args()
    graph = json.loads(args.graph.read_text())
    runpy.run_path(str(native.ROOT / "evidence/check-rattle-plan.py"))["audit"](graph, native.PROJECT)
    signal.signal(signal.SIGALRM, timeout)
    for control in (False, True):
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            native.prepare(work, args.base.resolve())
            shutil.copytree(native.PROJECT / "checks", work / "checks")
            path = work / "src/shutdown.rs"
            path.write_text(instrument(path.read_text(), control))
            binary = native.build(work, graph, entry="activation")
            if binary.read_bytes() != (work / native.OUT / "activation.verdict").read_bytes():
                raise ValueError("activation probe differs from its native verdict")
            signal.alarm(3 * WAIT)
            try:
                exercise(binary, control)
            finally:
                signal.alarm(0)
