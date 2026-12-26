"""Record per-head scratch capacity in native buffered reads. No sockets or timing."""
import csv
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.representations.borrowing.meter import instrument
from ..run import packets
from .build import prepare

WIDE, SMALL, LAST = packets("wide_first")
CASES = {"fresh_small": [LAST], "small": [SMALL] * 63 + [LAST],
         "wide_first": [WIDE] + [SMALL] * 62 + [LAST]}


def source(trial):
    args = ("initial_fields(mut policy, peer, mut rx, mut msg, 0, .None, mut scratch)"
            if trial == "after" else "read_fields(mut policy, peer, mut rx, mut msg, false, 0, .None)")
    # Baseline scratch is always local to read_fields. The empty outer
    # Bytes stands for its zero capacity crossing the call boundary.
    yield """namespace wire

priv fn measure(count: u64, first: str, middle: str, last: str) -> u8 needs { std.sys.Net, std.sys.Poll, std.sys.Clock, std.sys.Stdio } {
    let peer = std.os.from_raw(-1)
    defer { let _ = std.os.into_raw(move peer) }
    let scratch = std.bytes.Bytes.new()
    let rx = std.bytes.Bytes.new()
    for i in 0..count {
        if i + 1 == count { rx.push_str(last) }
        else if i == 0 { rx.push_str(first) }
        else { rx.push_str(middle) }
    }
    rx.push_str("GET")
    for i in 0..count {
        let policy = Buffered { protocol: "", selection: .Some(HeaderSelection { name: "X-Trace" }) }
        let msg = Incoming { capture: .Message, trailers: std.bytes.Bytes.new(), host: std.bytes.Bytes.new() }
        let entry = scratch.cap()
        if (READ_HEAD ?? 500) != 0 { return 1 }
        if scratch.len() != 0 || scratch.cap() > 64 || msg.close != (i + 1 == count) { return 1 }
        if msg.request.headers.len() != 0 || !std.bytes.eq(msg.host.view_of(), b"example.org") { return 1 }
        let lines = msg.meter_lines
        let copied = msg.meter_bytes
        let grows = msg.meter_grows
        let added = msg.meter_added
        let retained = scratch.cap()
        std.sys.Stdio.eprintln("meter,$i,$lines,$copied,$grows,$added,$entry,$retained")
    }
    if !std.bytes.eq(rx.view_of(), b"GET") { return 1 }
    0
}

pub fn main() -> u8 fails { std.sys.IoError } {
    provide { std.sys.Host } {
        let args = std.os.args()
        if args.len() != 1 { return 1 }
""".replace("READ_HEAD", args)
    for name, data in CASES.items():
        values = ", ".join(json.dumps(x.decode("ascii")) for x in [data[0], SMALL, LAST])
        yield f'        if args[0] == "{name}" {{ return measure({len(data)}, {values}) }}\n'
    yield "        1\n    }\n}\n"


def measure(trial, writer):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(work, trial, instrument)
        src = work / "src/blood"
        (src / "main.blood").write_text("".join(source(trial)))
        exe = work / "meter"
        subprocess.run(["blood", "build", "--release", "-o", exe], cwd=src, check=True, stdout=sys.stderr)
        for case, data in CASES.items():
            result = subprocess.run([exe, case], check=True, capture_output=True, text=True)
            rows = [tuple(map(int, line.split(",")[1:])) for line in result.stderr.splitlines()
                    if line.startswith("meter,")]
            previous = 0
            for i, (packet, row) in enumerate(zip(data, rows, strict=True)):
                index, lines, copied, grows, added, entry, retained = row
                expected = packet.split(b"\r\n")[:-1]
                assert index == i and lines == len(expected) and copied == sum(map(len, expected))
                assert entry == previous and (added > 0) == (grows > 0)
                assert entry + added >= max(map(len, expected))
                assert retained == (64 if trial == "after" and packet != WIDE else 0)
                writer.writerow([trial, case, len(data), *row])
                previous = retained


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable Python assertions")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("build,case,n,index,lines,copied_B,grows,added_B,entry_B,exit_B".split(","))
    for trial in ("before", "after"):
        measure(trial, writer)
