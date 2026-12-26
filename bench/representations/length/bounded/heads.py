"""Measure complete prebuffered heads, including the ordinary field gates."""
import csv
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.representations.borrowing.component import cpu
from bench.representations.borrowing.run import ORDERS
from .build import BUILDS, prepare

COUNT = dict(small=120000, fixed=120000, selected=120000, padded=20000, zero=120000)
DIGITS = dict(small=None, fixed="3", selected="3", padded="0" * 1023 + "3", zero="0")


def source():
    yield r"""namespace wire

priv fn head_probe(packet: str, suffix: [u8], iterations: u64, sized: bool, length: u64, selected: bool) -> u8 needs { std.sys.Net, std.sys.Poll, std.sys.Clock } {
    let peer = std.os.from_raw(-1)
    defer { let _ = std.os.into_raw(move peer) }
    let rx = std.bytes.Bytes.new()
    let name = if selected { "Content-Length" } else { "X-Trace" }
    for _i in 0..iterations {
        rx.clear()
        rx.push_str(packet)
        let policy = Buffered { protocol: "", selection: .Some(HeaderSelection { name }) }
        let msg = Incoming { capture: .Message, trailers: std.bytes.Bytes.new(), host: std.bytes.Bytes.new() }
        if (read_fields(mut policy, peer, mut rx, mut msg, false, 0, .None) ?? 500) != 0 { return 1 }
        if msg.sized != sized || msg.length != length || !std.bytes.eq(rx.view_of(), suffix) { return 1 }
        if selected {
            if msg.request.headers.len() != 1 || !std.bytes.eq(msg.request.headers[0].value.view_of(), b"3") { return 1 }
        } else if msg.request.headers.len() != 0 { return 1 }
    }
    0
}

pub fn main() -> u8 fails { std.sys.IoError } {
    provide { std.sys.Host } {
        let args = std.os.args()
        if args.len() != 1 { return 1 }
"""
    successor = "GET / HTTP/1.1\r\nHost: example.org\r\n\r\n"
    for case, count in COUNT.items():
        digits = DIGITS[case]
        body = "" if digits in (None, "0") else "abc"
        suffix = body + successor
        head = successor if digits is None else (
            f"POST /echo HTTP/1.1\r\nHost: example.org\r\nContent-Length: {digits}\r\n\r\n")
        yield (f'        if args[0] == "{case}" {{ return head_probe({json.dumps(head + suffix)}, '
               f'b{json.dumps(suffix)}, {count}, {json.dumps(digits is not None)}, {len(body)}, '
               f'{json.dumps(case == "selected")}) }}\n')
    yield "        1\n    }\n}\n"


def compile_heads(output: Path, trial: str):
    if trial == "copy":
        return  # The control executes the original baseline binary again.
    dest = output.resolve() / trial
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(work, trial)
        src = work / "src/blood"
        (src / "main.blood").write_text("".join(source()))
        subprocess.run(["blood", "build", "--release", "-o", dest / "heads"],
                       cwd=src, check=True, stdout=sys.stderr)


def measure(output: Path):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["round", "order", "case", "build", "n", "total_cpu_ns"])
    for cycle in range(8):
        for case, count in COUNT.items():
            for order, index in enumerate(ORDERS[cycle % len(ORDERS)]):
                trial = BUILDS[index]
                exe = output / ("before" if trial == "copy" else trial) / "heads"
                start = cpu()
                subprocess.run([exe, case], check=True, timeout=30)
                writer.writerow([cycle, order, case, trial, count, round((cpu() - start) * 1e9)])
                sys.stdout.flush()
