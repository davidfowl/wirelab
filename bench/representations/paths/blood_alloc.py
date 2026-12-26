"""Native Blood allocation probe. Start line through authority, excluding transport."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.once.blood_alloc import PROBE


def path_selection(root):
    # The original #251 checkout predates the shared path/slot discriminant.
    if "enum SelectionExtra" in (root / "src/blood/application.blood").read_text():
        return 'HeaderSelection { name: "", extra: .Paths(paths) }'
    return 'HeaderSelection { name: "", paths: .Some(paths) }'


def probe(root, output, by_path):
    code = PROBE.replace("X-Extra", "X-Trace")
    plan = 'HeaderSelection { name: "X-Trace" }'
    setup = ""
    if by_path:
        start = '    if parse_field(mut policy, b"Host: example.org"'
        if code.count(start) != 1:
            raise RuntimeError("unexpected start-line probe")
        code = code.replace(start, "    RequestPolicy.select_path(mut policy, req.request)\n" + start)
        setup = 'let paths: Vec<PathHeader> = [PathHeader { path: "/echo", header: "X-Trace" }]'
        plan = path_selection(root)
    # Resolve afresh for every exchange. The table lives outside the timed loop.
    code += f"""
pub fn bench_many(mut b: std.perf.Bencher) -> u64 {{
    let n: u64 = 0
    {setup}
    while b.step() {{
        let policy = Buffered {{ protocol: "", selection: .Some({plan}) }}
        n = ingest(mut policy, 32).black_box()
    }}
    n
}}
"""
    expected = 15 if by_path else 47
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for file in (root / "src/blood").glob("*.blood"):
            if file.is_file():
                shutil.copyfile(file, work / file.name)
        (work / "probe.blood").write_text(code)
        (work / "checks.tsv").write_text(f"bench_many\t{expected}\n")
        subprocess.run(["blood", "bench", "--samples", "10", "--min-ms", "120",
                        "--warmup-ms", "40", "--sums", "checks.tsv", "--save", output.resolve()],
                       cwd=work, check=True)
    [row] = json.loads(output.read_text())["rows"]
    if row["name"] != "wire.bench_many" or row["ck"] != expected:
        raise RuntimeError("unexpected field count")
    print(row["allocs"], row["heap_bytes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    probe(args.baseline, args.output / "before.json", False)
    probe(Path.cwd(), args.output / "after.json", True)
