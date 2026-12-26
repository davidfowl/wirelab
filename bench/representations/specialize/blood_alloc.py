"""Native Blood component allocation controls for capture and echo ownership."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.once.blood_alloc import PROBE
from bench.representations.paths.blood_alloc import path_selection


def probe(root, output, specialized):
    source = "namespace wire\n"
    checks = {}
    for size in [0, 1, 64]:
        plan = 'HeaderSelection { name: "X-Trace" }'
        setup = ""
        if size:
            rows = [f'PathHeader {{ path: "/cold{i}", header: "X-Trace" }}' for i in range(1, size)]
            rows.append('PathHeader { path: "/echo", header: "X-Trace" }')
            setup = 'let paths: Vec<PathHeader> = [' + ', '.join(rows) + ']'
            plan = path_selection(root)
        for case, count, value in [("small", 0, "x"), ("wide", 1, "x" * 4096), ("many", 32, "abcdefghijklmnop")]:
            name = f"{case}_{size}"
            ingest = PROBE.replace("namespace wire", "").replace("fn ingest(", f"fn ingest_{name}(")
            ingest = ingest.replace("X-Extra: abcdefghijklmnop", "X-Trace: " + value)
            marker = '    if parse_field(mut policy, b"Host: example.org"'
            assert ingest.count(marker) == 1
            source += ingest.replace(marker, "    RequestPolicy.select_path(mut policy, req.request)\n" + marker)
            source += f"""
pub fn bench_{name}(mut b: std.perf.Bencher) -> u64 {{
    let n: u64 = 0
    {setup}
    while b.step() {{
        let policy = Buffered {{ protocol: "", selection: .Some({plan}) }}
        n = ingest_{name}(mut policy, {count}).black_box()
    }}
    n
}}
"""
            checks[name] = 15 + (0 if size else count)
    for length in [3, 4096]:
        echo = "res.body.push_bytes(req.body.view_of())"
        if specialized:
            echo = "res.echo_body = true\n        if !take_echo(mut req, mut res, false) { return 0 }"
        source += f"""
pub fn bench_echo_{length}(mut b: std.perf.Bencher) -> u64 {{
    let n: u64 = 0
    while b.step() {{
        let req = Request {{}}
        req.body.push_str("{'x' * length}")
        let res = Response {{}}
        {echo}
        n = res.body.len().black_box()
    }}
    n
}}
"""
        checks[f"echo_{length}"] = length
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for path in (root / "src/blood").glob("*.blood"):
            if path.is_file():
                shutil.copyfile(path, work / path.name)
        (work / "probe.blood").write_text(source)
        (work / "checks.tsv").write_text("".join(f"bench_{name}\t{value}\n" for name, value in checks.items()))
        subprocess.run(["blood", "bench", "--samples", "10", "--min-ms", "120", "--warmup-ms", "40",
                        "--sums", "checks.tsv", "--save", output.resolve()], cwd=work, check=True)
    rows = json.loads(output.read_text())["rows"]
    assert {r["name"]: r["ck"] for r in rows} == {"wire.bench_" + k: v for k, v in checks.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    probe(args.baseline, args.output / "before.json", False)
    probe(Path.cwd(), args.output / "after.json", True)
