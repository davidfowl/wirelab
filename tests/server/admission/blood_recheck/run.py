"""Control arrival on both sides of a Blood idle worker's last receive."""
import argparse
import hashlib
import json
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import time

from tests.interop import port_lock
from tests.library.idle_slots import Client, GET, IDLE_MS, LIMIT

ROOT = Path(__file__).resolve().parents[4]
PORT = 18193
OLD = "        if full && should_give_up(listener, index) { return .Expired }"
SELECT = "        if full && should_give_up(listener, index) {"
END = "            return .Expired"
GATE = r'''
priv fn hold_selection(label: str) needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out("$label\n")?
    let input = std.bytes.Bytes.new()
    if std.sys.Stdio.read_in_max(mut input, 1)? != 1 { fail std.sys.io_of(std.os.EIO, "") }
}
'''


def change(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"expected one site for {old}")
    return text.replace(old, new)


def build(work, old):
    for part in ("src/blood", "examples/blood"):
        (work / part).mkdir(parents=True)
        for source in (ROOT / part).glob("[!.]*.blood"):
            (work / part / source.name).write_bytes(source.read_bytes())
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
    example = work / "examples/blood"
    app = example / "main.blood"
    app.write_text(change(app.read_text(), "wire.ServerOptions {}", "wire.ServerOptions { workers: 1 }"))
    path = work / "src/blood/idle.blood"
    text = path.read_text()
    if old:
        if OLD not in text:
            begin = text.index(SELECT)
            end = text.index("\n        }", text.index(END, begin))
            text = text[:begin] + OLD + text[end + len("\n        }"):]
        text = change(text, OLD, SELECT + "\n" + END + "\n        }")
    text = change(text, SELECT, SELECT + """
            let stamps = listener.since.view_of()
            let age = std.sys.Clock.now() - stamps[index].load(.SeqCst)
            hold_selection("selected $age")?""")
    text = change(text, END, '            hold_selection("expire")?\n' + END)
    if not old:
        text = change(text, "            if arrived(peer, mut rx)? is .Some(next) { return next }",
                      '''            if arrived(peer, mut rx)? is .Some(next) {
                let n = rx.len()
                std.sys.Stdio.write_out("received $n\\n")?
                return next
            }''')
    text = text.replace("-> Next needs { std.sys.Net, std.sys.Poll, std.sys.Clock }",
                        "-> Next needs { std.sys.Net, std.sys.Poll, std.sys.Clock, std.sys.Stdio }")
    path.write_text(text + GATE)
    subprocess.run(["blood", "build", "-o", "probe"], cwd=example, timeout=300, check=True)
    return example / "probe"


def event(proc, expected):
    if not select.select([proc.stdout], [], [], 5)[0]:
        raise TimeoutError(expected)
    line = proc.stdout.readline()
    if expected == "selected" and line.startswith(b"selected "):
        age = int(line.split()[1])
        if age < IDLE_MS * 1_000_000:
            raise AssertionError(f"selected after only {age} ns")
        return age
    if line != (expected + "\n").encode():
        raise ValueError((line, expected))


def connect(proc):
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError("listener exited")
        try:
            return Client(PORT)
        except ConnectionRefusedError:
            time.sleep(.02)
    raise TimeoutError("listener startup")


def check(app, old, count, late=False):
    with port_lock(PORT), subprocess.Popen([app, str(PORT)], stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, bufsize=0) as proc:
        first = waiter = None
        try:
            first = connect(proc)
            first.get()
            start = time.monotonic_ns()
            waiter = Client(PORT)
            waiter.peer.sendall(GET)
            age = event(proc, "selected")
            selected = time.monotonic_ns()
            if count and not late:
                first.peer.sendall(GET[:count])
            proc.stdin.write(b"x")
            kept = count and not old and not late
            if kept:
                event(proc, f"received {count}")
                if count < len(GET):
                    first.peer.sendall(GET[count:])
                first.reply()
                result = "200"
            else:
                event(proc, "expire")
                if late:
                    first.peer.sendall(GET)
                proc.stdin.write(b"x")
                try:
                    assert first.reader.read(1) == b"", "unexpected response"
                    result = "EOF"
                except ConnectionResetError:
                    if not count:
                        raise
                    result = "reset"
            first.close()
            first = None
            waiter.reply()
            done = time.monotonic_ns()
            if not count and (done - start) / 1e9 >= LIMIT:
                raise AssertionError("silent admission missed one second")
            return dict(old=old, count=count, late=late, result=result,
                        idle_ns=age, selection_ns=selected - start, waiter_ns=done - start)
        finally:
            if first:
                first.close()
            if waiter:
                waiter.close()
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def run(old):
    with tempfile.TemporaryDirectory() as temp:
        app = build(Path(temp), old)
        print(json.dumps(dict(old=old, sha256=hashlib.sha256(app.read_bytes()).hexdigest())))
        for count in (0, 1, len(GET)):
            print(json.dumps(check(app, old, count)), flush=True)
        if not old:
            print(json.dumps(check(app, old, len(GET), late=True)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", action="store_true")
    if not __debug__:
        parser.error("enable assertions")
    run(parser.parse_args().old)
