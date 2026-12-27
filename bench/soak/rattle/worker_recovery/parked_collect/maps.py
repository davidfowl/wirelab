"""Keep socket read spans and mapping sizes on fresh, single-worker listeners."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import re
import socket
import subprocess
import tempfile

from conformance.run import child, equal, HOST, reply, TIMEOUT
from ..last_growth import sizes
from ..report import require
from ..visit import probe, replay

HERE = Path(__file__).parent
ARMS = ("ordinary", "charged")
KINDS = ("fixed", "chunk", "many")
STEPS = (1, 8192, 8193, 129024, 129025, 258048, 258049, sizes.LIMIT)


def cases(kind):
    sums = {n: sizes.run.checksum(sizes.DATA[:n]) for n in STEPS}
    return [(kind, n, *probe.pair(kind, n, sums)) for n in STEPS]


def observe(app, plan, folder):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    cmd = ["strace", "--kill-on-exit", "-ff", "-qq", "-s", "0", "-yy", "-o", str(folder / "calls"),
           "-e", "trace=read,readv,recvfrom,recvmsg,mmap,mremap,munmap",
           str(app.resolve()), str(port), "1", str(sizes.LIMIT)]
    with child(cmd, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            sock, reader = probe.credit.connect(stack, port, proc)
            for _, _, wire, expected, _ in plan:
                sock.sendall(wire)
                reply(reader, {"status": 200, "length": len(expected)}, expected)
                free = str(sizes.LIMIT).encode()
                reply(reader, {"status": 200, "length": len(free)}, free)
            sock.shutdown(socket.SHUT_WR)
            equal(reader.read(1), b"", "EOF after pairs")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "listener exit")
        equal(proc.stdout.read(), b"stopped\n", "drained")


def mappings(folder):
    logs = [path.read_text().splitlines() for path in folder.glob("calls.*")]
    worker, = [lines for lines in logs if any("<TCP:" in line for line in lines)]
    offset = 0
    for line in worker:
        if "<TCP:" in line:
            # probe.spans checks every TCP line separately.
            offset += int(line.rsplit("=", 1)[1])
        elif line.startswith(("mmap(", "munmap(", "mremap(")):
            call = re.match(r"(mmap|munmap|mremap)\([^,]+, (\d+)(?:, (\d+))?", line)
            require(call is not None and " = -" not in line, "unexpected memory call")
            kind, size, new = call.groups()
            yield [offset, kind, int(size), int(new or 0)]


def capture(app):
    digest, = probe.credit.pins("Rattle", app)
    for kind in KINDS:
        plan = cases(kind)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            observe(app, plan, folder)
            rows = list(probe.assign(probe.spans(folder), plan))
            events = list(mappings(folder))
        equal(probe.credit.pins("Rattle", app), [digest], "changed adapter")
        print(json.dumps(dict(sha256=digest, reads=rows, maps=events), separators=(",", ":")), flush=True)


def check(events, spans):
    offsets = {0}
    end = 0
    for span in spans:
        end += span[-1]
        offsets.add(end)
    previous = 0
    for at, op, size, new in events:
        require(type(at) is int and at in offsets and at >= previous, "not a read boundary")
        require(op in ("mmap", "munmap", "mremap") and type(size) is int and size > 0, "mapping")
        require(type(new) is int and (new > 0 if op == "mremap" else new == 0), "remap size")
        previous = at


def first_crossing(plan):
    # The seventh pair carries exactly 258,049 bytes. Exclude the pipelined
    # credit query and, for chunks, the final data CRLF and terminating chunk.
    start = 0
    for kind, n, wire, _, _ in plan:
        if n == 258049:
            ending = (b"" if kind == "fixed" else b"\r\n0\r\n\r\n") + probe.credit.FREE
            require(wire.endswith(ending), "unexpected payload suffix")
            return start + len(wire) - len(ending)
        start += len(wire)
    raise ValueError("no threshold pair")


def direct(spans):
    # Visit.projection has already established a single contiguous payload
    # range for any non-buffer-width socket offer. Pending BufReader bytes
    # must have been drained for a direct read to reach the socket.
    for width, head, _, cursor, offer, _ in spans:
        if offer != width and cursor <= head + 258048:
            require(cursor + offer <= head + 258048, "direct first crossing")


def summary(events, crossing, *, charged):
    # The pinned heap maps large blocks in 512 KiB units. Count these
    # spans without assuming that each corresponds to a specific object.
    unit = 1 << 19
    large = [(at, op, size, new) for at, op, size, new in events
             if op != "munmap" and size % unit == 0]
    require(large, "missing large mapping")
    if charged:
        require(large[0][0] >= crossing, "large mapping before crossing")
        require(all(op == "mmap" for _, op, _, _ in large), "intermediate remap")
        require(any(size == sizes.LIMIT + unit for _, _, size, _ in large), "no full reservation")
    return large


def verify(path, *, charged=False):
    digest = None
    all_spans = []
    with path.open() as stream:
        for kind, row in zip(KINDS, map(json.loads, stream), strict=True):
            digest = digest or row["sha256"]
            require(digest == row["sha256"] and len(digest) == 64 and
                    bytes.fromhex(digest).hex() == digest, "changed build")
            plan = cases(kind)
            spans = list(replay.projection(8192, row["reads"], plan))
            check(row["maps"], spans)
            if charged:
                direct(spans)
            print(kind, len(spans), summary(row["maps"], first_crossing(plan), charged=charged))
            all_spans.extend(spans)
    print(digest, replay.lean(all_spans))
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.capture)
    else:
        verify(args.verify)
