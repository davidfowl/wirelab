"""Count heap traffic during native parse_field, separate from whole-head timing."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from .build import BUILDS, prepare

# Public framing cases, with and without application-visible spelling.
CASES = {"short": ("3", False, 0), "padded": ("0" * 1023 + "3", False, 0),
         "selected": ("003", True, 0), "over": ("16777217", True, 413),
         "syntax": ("18446744073709551616x", True, 400)}


def probe(root, trial):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(work, trial)
        src = work / "probe"
        src.mkdir()
        for path in (work / "src/blood").glob("*.blood"):
            shutil.copyfile(path, src / path.name)
        # Keep the benchmark outside of any application package.
        code, expected = "namespace wire\n", {}
        for name, (digits, selected, status) in CASES.items():
            capture = "Content-Length" if selected else "X-Trace"
            kept = int(selected and (not status or trial != "trial"))
            expected["bench_" + name] = (status or 3) + kept
            code += f"""
pub fn bench_{name}(mut b: std.perf.Bencher) -> u64 {{
    let policy = Buffered {{ protocol: "", selection: .Some(HeaderSelection {{ name: "{capture}" }}) }}
    let n: u64 = 0
    while b.step() {{
        let req = Incoming {{ capture: .Message, trailers: std.bytes.Bytes.new(), host: std.bytes.Bytes.new() }}
        let result = parse_field(mut policy, b"Content-Length: {digits}", mut req, false)
        if result != {status} || req.sized != {str(not status).lower()} {{ return 0 }}
        n = (result.to_u64() + req.length + req.request.headers.len()).black_box()
    }}
    n
}}
"""
        (src / "probe.blood").write_text(code)
        (src / "checks.tsv").write_text("".join(f"{k}\t{v}\n" for k, v in expected.items()))
        dest = root / trial / "alloc.json"
        subprocess.run(["blood", "bench", "--samples", "10", "--min-ms", "120", "--warmup-ms", "40",
                        "--sums", "checks.tsv", "--save", dest], check=True, cwd=src, stdout=sys.stderr)
        rows = json.loads(dest.read_text())["rows"]
        assert {r["name"]: r["ck"] for r in rows} == {"wire." + k: v for k, v in expected.items()}
        for row in rows:
            yield trial, row["name"].removeprefix("wire.bench_"), row["ck"], row["allocs"], row["heap_bytes"]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "case", "checksum", "allocations", "bytes"])
    for trial in BUILDS[:-1]:
        writer.writerows(probe(Path(sys.argv[1]).resolve(), trial))
