"""Count allocations inside Blood start-line and field processing, separate from TCP."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

PROBE = """
namespace wire

priv fn ingest(mut policy: Buffered, count: u64) -> u64 {
    let req = Incoming { capture: .Message, trailers: std.bytes.Bytes.new(), host: std.bytes.Bytes.new() }
    if start_line(mut policy, b"GET / HTTP/1.1", mut req) != 0 { return 0 }
    if parse_field(mut policy, b"Host: example.org", mut req, false) != 0 { return 0 }
    for _i in 0..count {
        if parse_field(mut policy, b"X-Extra: abcdefghijklmnop", mut req, false) != 0 { return 0 }
    }
    req.request.authority = std.mem.replace<std.bytes.Bytes>(mut req.host, std.bytes.Bytes.new())
    one_authority(mut req.request)
    req.request.method.len() + req.request.target.len() + req.request.authority.len() + req.request.headers.len()
}
"""

CASES = {"small": (0, ""), "many": (32, ""), "save": (32, "X-Extra")}


def run(root, projected, file):
    with TemporaryDirectory() as folder:
        work = Path(folder)
        for path in (root / "src/blood").glob("*.blood"):
            if path.is_file():
                shutil.copyfile(path, work / path.name)
        code = PROBE
        expected = {}
        for case, (count, name) in CASES.items():
            selection = f', selection: .Some(HeaderSelection {{ name: "{name}" }})' if projected else ""
            code += f"""
pub fn bench_{case}(mut b: std.perf.Bencher) -> u64 {{
    let n: u64 = 0
    let policy = Buffered {{ protocol: ""{selection} }}
    while b.step() {{ n = ingest(mut policy, {count}).black_box() }}
    n
}}
"""
            expected["bench_" + case] = 15 + ((count if name else 0) if projected else count + 1)
        (work / "probe.blood").write_text(code)
        (work / "checks.tsv").write_text("".join(f"{k}\t{v}\n" for k, v in expected.items()))
        subprocess.run(["blood", "bench", "--samples", "10", "--min-ms", "120",
                        "--warmup-ms", "40", "--sums", "checks.tsv", "--save", file.resolve()],
                       cwd=work, check=True)
        rows = json.loads(file.read_text())["rows"]
        if {r["name"]: r["ck"] for r in rows} != {"wire." + k: v for k, v in expected.items()}:
            raise RuntimeError("unexpected field counts")
        for row in rows:
            print(row["name"], row["allocs"], row["heap_bytes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("file", type=Path)
    parser.add_argument("--projected", action="store_true")
    args = parser.parse_args()
    run(args.root, args.projected, args.file)
