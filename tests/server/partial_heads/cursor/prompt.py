"""Count complete and partial request-head decisions outside the timed trials."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic, sleep

from ..run import COUNT, GET, HELLO, PORT, WARM, connect, prompt, response, server
from .build import ROOT, edit, enable_output
from .timing import PLACEMENT, SHORT, digest, require


def build(tree, pin):
    source = subprocess.check_output(["git", "archive", pin, "*.blood"], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=source, check=True)
    wire = tree / "src/blood"
    enable_output(wire)
    edit(wire / "room.blood", ("priv linear struct Visit {", """priv linear struct Visit {
    entire: u64 = 0,
    partial: u64 = 0,"""))
    edit(wire / "idle.blood", ("if whole_head(rx.view_of(), judged) { return .Request }",
                              """if whole_head(rx.view_of(), judged) {
                visit.entire += 1
                return .Request
            }
            visit.partial += 1"""))
    edit(wire / "shutdown.blood", ("    guest.used = visit.used", r"""    let entire = visit.entire
    let partial = visit.partial
    if entire + partial != 0 {
        std.sys.Stdio.write_err_bytes("$entire $partial\n") ?? ()
    }
    guest.used = visit.used"""))
    example = tree / "examples/blood"
    subprocess.run(["blood", "build", "-o", "hello"], cwd=example,
                   stdout=subprocess.DEVNULL, check=True)
    return example / "hello"


def counts(stream, expected):
    # The last response can reach the reader before the worker logs its
    # return. Read without moving the child's shared file position.
    fd = stream.fileno()
    deadline = monotonic() + 3
    while True:
        data = os.pread(fd, os.fstat(fd).st_size, 0)
        rows = [tuple(map(int, line.split())) for line in data.splitlines()]
        require(all(len(row) == 2 and min(row) >= 0 for row in rows), "event")
        pair = tuple(map(sum, zip(*rows))) if rows else (0, 0)
        if pair[0] >= expected or monotonic() >= deadline:
            return pair
        sleep(.005)


def trial(binary, load, pin, placement):
    client, server_cpus = PLACEMENT[placement]
    os.sched_setaffinity(0, client)
    command = [str(binary), str(PORT)]
    if placement == "apart":
        command[:0] = ["taskset", "-c", "1"]
    # Wait until a worker has actually returned the unfinished G. A single
    # write split into two sends would not guarantee two decisions.
    with TemporaryFile() as log:
        with server(command, PORT, stderr=log), connect(PORT) as peer:
            peer.sendall(GET[:1])
            limit = monotonic() + 3
            while log.tell() == 0 and monotonic() < limit:
                sleep(.001)
            require(log.tell() > 0, "missing split control")
            peer.sendall(GET[1:])
            with peer.makefile("rb") as reader:
                response(reader, 200, HELLO)
            split = counts(log, 1)
        require(split == (1, 1), f"split control {split}")
    with TemporaryFile() as log:
        with server(command, PORT, stderr=log) as proc:
            require(sorted(os.sched_getaffinity(proc.pid)) == server_cpus, "placement")
            prompt(proc.pid, load)
            whole, partial = counts(log, WARM + COUNT)
        require(whole == WARM + COUNT, "missing completion")
    return dict(pin=pin, placement=placement, binary=digest(binary), load=digest(load), split=split,
                requests=WARM + COUNT, whole=whole, partial=partial)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for name, pin in SHORT.items():
        target = args.root.resolve() / ("count-" + name)
        if args.build:
            with TemporaryDirectory() as tmp:
                binary = build(Path(tmp), pin)
                target.write_bytes(binary.read_bytes())
                target.chmod(0o700)
        else:
            for placement in PLACEMENT:
                print(json.dumps(trial(target, args.root.resolve() / "load", pin, placement)), flush=True)
