"""Time complete buffered Blood heads in fresh processes with no socket reads."""
import argparse
import csv
import json
from pathlib import Path
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.representations.borrowing.build import prepare
from bench.representations.borrowing.run import BUILDS, ORDERS

FIELDS = {"small": "", "many": "X-Extra: abcdefghijklmnop\r\n" * 32,
          "wide": "X-Pad: " + "x" * 4096 + "\r\n", "large": "X-Trace: " + "x" * 4096 + "\r\n",
          "repeated": "X-Trace: one\r\nx-trace: two\r\n"}
COUNT = dict(small=120000, many=20000, wide=10000, large=10000, repeated=60000)


def source():
    # A fixed successor prefix checks that only this head's bytes are consumed.
    yield r"""namespace wire

priv fn head_probe(fields: str, iterations: u64, expected: u64) -> u8 needs { std.sys.Net, std.sys.Poll, std.sys.Clock } {
    let peer = std.os.from_raw(-1)
    defer { let _ = std.os.into_raw(move peer) }
    let rx = std.bytes.Bytes.new()
    for _i in 0..iterations {
        rx.clear()
        rx.push_str("GET / HTTP/1.1\r\nHost: example.org\r\n")
        rx.push_str(fields)
        rx.push_str("\r\nGET")
        let policy = Buffered { protocol: "", selection: .Some(HeaderSelection { name: "X-Trace" }) }
        let msg = Incoming { capture: .Message, trailers: std.bytes.Bytes.new(), host: std.bytes.Bytes.new() }
        if (read_fields(mut policy, peer, mut rx, mut msg, false, 0, .None) ?? 500) != 0 { return 1 }
        if !std.bytes.eq(rx.view_of(), b"GET") || msg.request.headers.len() != expected { return 1 }
    }
    0
}

pub fn main() -> u8 fails { std.sys.IoError } {
    provide { std.sys.Host } {
        let args = std.os.args()
        if args.len() != 1 { return 1 }
"""
    for name, value in FIELDS.items():
        expected = value.lower().count("x-trace:")
        yield f'        if args[0] == "{name}" {{ return head_probe({json.dumps(value)}, {COUNT[name]}, {expected}) }}\n'
    yield "        1\n    }\n}\n"


def compile_trial(output, trial):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(Path.cwd(), work, trial)
        src = work / "src/blood"
        (src / "main.blood").write_text("".join(source()))
        subprocess.run(["blood", "build", "--release", "-o", output / trial / "heads"],
                       check=True, cwd=src, stdout=sys.stderr)


def cpu():
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    return child.ru_utime + child.ru_stime


def measure(output, *, builds=BUILDS):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["round", "order", "case", "build", "n", "total_cpu_ns"])
    for cycle in range(8):
        for name, count in COUNT.items():
            for order, index in enumerate(ORDERS[cycle % 4]):
                trial = builds[index]
                exe = output / ("before" if trial == "copy" else trial) / "heads"
                start = cpu()
                subprocess.run([exe, name], check=True, timeout=30)
                writer.writerow([cycle, order, name, trial, count, round((cpu() - start) * 1e9)])
                sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--build", nargs="+", choices=["before", "direct", "helper"])
    args = parser.parse_args()
    if args.build:
        for trial in args.build:
            compile_trial(args.output.resolve(), trial)
    else:
        measure(args.output.resolve())
