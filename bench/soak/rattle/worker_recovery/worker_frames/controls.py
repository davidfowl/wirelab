"""Separate one-worker byte and syscall witnesses from the timed comparisons."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import re
import socket
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from conformance.run import HOST, TIMEOUT, child, equal, reply
from ..fixed_stage import controls as prior
from ..report import require
from .capture import HERE, ARMS, pins

BLOCK = 16384
LENGTH = BLOCK * 251 + 1


def observe(app, folder):
    """A full period of starting offsets followed by a one-byte tail."""
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    cmd = ["strace", "--kill-on-exit", "-ff", "-qq", "-s", "0", "-yy", "-o", str(folder / "calls"),
           "-e", "trace=write,writev,sendto,sendmsg", str(app.resolve()), str(port), "1", "4194304"]
    expected = bytes(range(251)) * BLOCK + b"\0"
    with child(cmd, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            peer, reader = prior.previous.credit.connect(stack, port, proc)
            peer.sendall(b"GET /bytes/%d HTTP/1.1\r\nHost: a\r\n\r\n" % LENGTH)
            reply(reader, {"status": 200, "length": LENGTH}, expected)
            peer.shutdown(socket.SHUT_WR)
            equal(reader.read(1), b"", "EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "graceful stop")
    writes = [[line for line in path.read_text().splitlines() if "<TCP:" in line]
              for path in folder.glob("calls.*")]
    lines, = [group for group in writes if group]
    return lines


def counts(lines):
    result = []
    for line in lines:
        match = re.fullmatch(r'sendto\(\d+<TCP:.*>, ""\.\.\., (\d+), MSG_NOSIGNAL, NULL, 0\)\s+= (\d+)', line)
        require(match is not None, "unexpected TCP write")
        result.append(list(map(int, match.groups())))
    return result


def check_writes(rows, hashes):
    arg = ["lean", "-DwarningAsError=true", "--run", HERE / "Pattern.lean", str(LENGTH)]
    out = subprocess.check_output(arg, text=True, timeout=90)
    model = [list(map(int, line.split(","))) for line in out.splitlines()]
    expected = [[LENGTH, at % 251, min(BLOCK, LENGTH - at)] for at in range(0, LENGTH, BLOCK)]
    require(model == expected and {offset for _, offset, _ in model} == set(range(251)), "write model")
    for row, arm in zip(rows, ARMS, strict=True):
        require(row["build"] == arm and row["sha256"] == hashes[arm] and row["bytes"] == LENGTH,
                "download identity")
        head, *body = row["writes"]
        require(head == [81, 81] and body == [[size, size] for _, _, size in model],
                "different write boundary or short send")


def held():
    # The existing staged upload test selects its capacity expectations
    # by role. Bind just that role to the new pair of verified publications.
    hashes = pins()
    return {"stage": hashes["shared"], "hold": hashes["shared_hold"]}


def check(path):
    check_writes(prior.records(path / "downloads.jsonl"), pins())
    with patch.object(prior, "ARMS", ("stage",)):
        prior.check(path, held())


def capture(root, dest):
    hashes = pins()
    prior.previous.identify(root, hashes)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for role, build in (("stage", "shared"), ("hold", "shared_hold")):
            for extension in ("", ".verdict"):
                (folder / (role + extension)).symlink_to(root / (build + extension))
        with patch.object(prior, "ARMS", ("stage",)), patch.object(prior, "pins", held):
            prior.capture(folder, dest)
    with (dest / "downloads.jsonl").open("x") as log:
        for arm in ARMS:
            with TemporaryDirectory() as tmp:
                writes = counts(observe(root / arm, Path(tmp)))
            row = dict(build=arm, sha256=hashes[arm], bytes=LENGTH, writes=writes)
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    prior.previous.identify(root, hashes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    capture(args.root.resolve(), args.dest)
    check(args.dest)
