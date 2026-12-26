"""Count line scratch writes in a disposable Blood build, separate from timings.

Run from the repository root after sourcing env.sh. Use one output directory.
  python -m bench.representations.borrowing.meter /tmp/lines before direct helper --build .
  python tools/netns.py python -m bench.representations.borrowing.meter /tmp/lines before direct helper
"""
import argparse
import csv
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile

from bench.representations.borrowing.build import CONSUMER, prepare
from bench.representations.classification.run import fields, run


def instrument(work):
    # Only read_fields uses this copy. Chunk framing and payload staging keep
    # their original scratch and are deliberately outside the meter.
    src = work / "src/blood"
    path = src / "server.blood"
    source = path.read_text()
    start = source.index("priv fn bounded_line(")
    end = source.index("\n}", start) + 2
    reader = source[start:end].replace("bounded_line(", "meter_line(mut req: Incoming, ")
    push, = [line for line in reader.splitlines() if "dst.push_bytes(" in line]
    indent = push[:len(push) - len(push.lstrip())]
    reader = reader.replace(push, indent + "let previous = dst.cap()\n" + push + f"""
{indent}req.meter_lines += 1
{indent}req.meter_bytes += dst.len()
{indent}if dst.cap() > previous {{
{indent}    req.meter_grows += 1
{indent}    req.meter_added += dst.cap() - previous
{indent}}}""")
    start = source.index("priv fn read_fields<")
    end = source.index("\n}", start)
    fields = source[start:end].replace("bounded_line(", "meter_line(mut req, ")
    assert "let read = meter_line(" in fields
    path.write_text(source[:start] + fields + source[end:] + "\n" + reader + "\n")

    path = src / "request.blood"
    source = path.read_text()
    marker = "priv struct Incoming {"
    assert source.count(marker) == 1
    path.write_text(source.replace(marker, marker + """
    meter_lines: u64 = 0,
    meter_bytes: u64 = 0,
    meter_grows: u64 = 0,
    meter_added: u64 = 0,"""))

    # The checked routes all use buffered input. At this point trailers
    # have been consumed, and we can log once via the normal Stdio service.
    path = src / "application.blood"
    source = path.read_text()
    marker = "            req.request.body = move data"
    assert source.count(marker) == 1
    path.write_text(source.replace(marker, """            let lines = req.meter_lines
            let copied = req.meter_bytes
            let grows = req.meter_grows
            let added = req.meter_added
            std.sys.Stdio.eprintln("meter,$lines,$copied,$grows,$added")
""" + marker))


def build(root, binary, trial):
    binary.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(root, work, trial)
        instrument(work)
        subprocess.run(["blood", "build", "--release", "-o", binary], cwd=work / CONSUMER, check=True)


def measure(binary, trial, case):
    with TemporaryFile() as log:
        with run.server([binary, str(run.PORT)], run.PORT, stderr=log):
            samples, signature = run.drive(case, 2)
        log.seek(0)
        records = [tuple(map(int, row.split(b",")[1:])) for row in log if row.startswith(b"meter,")]
    assert len(records) == len(samples) == 2 * run.PER_CONNECTION

    # Check the actual writes against the request shape, independently of
    # capacities. Blank lines count as pushes of length zero on the baseline.
    post = case == "echo" or case in run.FIXED_PATHS
    path = run.FIXED_PATHS.get(case, b"/echo" if post else b"/")
    for close in (False, True):
        extra = b"Connection: close\r\n" if close else b""
        packet = run.request(b"POST" if post else b"GET", path, run.CASES[case] + extra)
        expected = packet.split(b"\r\n")[:-1]
        if case == "echo":
            assert run.CHUNKED == b"3\r\nabc\r\n0\r\nX-Note: end\r\n\r\n"
            expected.extend([b"X-Note: end", b""])
        if trial != "before":
            expected = expected[:1]
        rows = [r for i, r in enumerate(records, 1) if (i % run.PER_CONNECTION == 0) == close]
        assert len(set(rows)) == 1
        lines, copied, grows, added = rows[0]
        assert (lines, copied) == (len(expected), sum(map(len, expected)))
        assert 0 <= grows <= lines and added >= 0
        yield (trial, case, int(close), len(rows), lines, copied, copied - len(expected[0]), grows, added, signature)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("trials", nargs="+", choices=["before", "direct", "helper"])
    parser.add_argument("--build", type=Path, help="build only, from this baseline")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    fields()
    run.PORT = 19701
    signatures = {}
    writer = csv.writer(sys.stdout, lineterminator="\n")
    if not args.build:
        writer.writerow("build,case,close,n,pushes,copied_bytes,field_bytes,cap_increases,cap_bytes_added,signature".split(","))
    for trial in args.trials:
        binary = args.output.resolve() / trial / "meter"
        if args.build:
            build(args.build.resolve(), binary, trial)
            continue
        for case in ("small", "wide", "many", "one", "absent", "large", "fixed", "echo", "near", "long"):
            for row in measure(binary, trial, case):
                assert signatures.setdefault(case, row[-1]) == row[-1]
                writer.writerow(row)
