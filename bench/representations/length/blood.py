"""Measure Blood field processing separately from the socket and read_fields gates."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


def probe(root, dest):
    program = "namespace wire\n"
    expected = {}
    for name, digits, selected in [("short", "3", False), ("padded", "0" * 63 + "3", False),
                                   ("selected", "003", True)]:
        capture = "Content-Length" if selected else "X-Trace"
        expected["bench_" + name] = 3 + int(selected)
        program += f"""
pub fn bench_{name}(mut b: std.perf.Bencher) -> u64 {{
    let policy = Buffered {{ protocol: "", selection: .Some(HeaderSelection {{ name: "{capture}" }}) }}
    let n: u64 = 0
    while b.step() {{
        let req = Incoming {{ capture: .Message, trailers: std.bytes.Bytes.new(), host: std.bytes.Bytes.new() }}
        if parse_field(mut policy, b"Content-Length: {digits}", mut req, false) != 0 || !req.sized {{ return 0 }}
        n = (req.length + req.request.headers.len()).black_box()
    }}
    n
}}
"""
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for path in (root / "src/blood").glob("*.blood"):
            if path.is_file():
                shutil.copyfile(path, work / path.name)
        (work / "probe.blood").write_text(program)
        (work / "checks.tsv").write_text("".join(f"{k}\t{v}\n" for k, v in expected.items()))
        subprocess.run(["blood", "bench", "--samples", "10", "--min-ms", "120", "--warmup-ms", "40",
                        "--sums", "checks.tsv", "--save", dest.resolve()], check=True, cwd=work)
    results = json.loads(dest.read_text())["rows"]
    if {row["name"]: row["ck"] for row in results} != {"wire." + k: v for k, v in expected.items()}:
        raise ValueError("field count or length changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    args.dest.mkdir(parents=True, exist_ok=True)
    probe(args.baseline, args.dest / "before.json")
    probe(Path.cwd(), args.dest / "after.json")
