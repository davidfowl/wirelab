"""Run native message benchmarks against two source trees, outside either checkout."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CHECKS = {"get": 26, "fields": 58, "pipeline": 752, "reply": 32}


def prepare(root, work):
    lib = root / "src/blood"
    for path in lib.glob("*.blood"):
        if path.is_file():
            shutil.copyfile(path, work / path.name)
    # Use each tree's own preflight loop and authority handoff. Substitute a
    # constant connection authority and the default limit without opening TCP.
    app = (lib / "application.blood").read_text()
    pipe = (lib / "pipeline.blood").read_text()
    assign = app[app.index("            req.request.authority"):app.index("            one_authority")]
    loop = pipe[pipe.index("    let batch ="):pipe.index("    client.ready =")]
    loop = loop.replace("client.authority.view_of()", 'b"example.org"')
    loop = loop.replace("client.options.max_request_body_bytes", "MAX_BODY_BYTES")
    modern = "enum Capture " in (lib / "request.blood").read_text()
    code = (HERE / "probe.blood.in").read_text()
    code = code.replace("@AUTHORITY@", assign.strip()).replace("@PIPELINE@", loop.replace("return false", "return 0").rstrip())
    code = code.replace("@HEADERS@", "request.headers" if modern else "reply_headers")
    code = code.replace("@REQUEST@", "capture: .Message" if modern else "capture: true")
    code = code.replace("@REPLY@", "capture: .Message" if modern else "capture: true, collect_reply: true")
    (work / "probe.blood").write_text(code)


def run(root, snapshot):
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        prepare(root, work)
        sums = work / "checks.tsv"
        sums.write_text("".join(f"bench_{key}\t{n}\n" for key, n in CHECKS.items()))
        subprocess.run(["blood", "bench", "--samples", "15", "--min-ms", "150",
                        "--warmup-ms", "40", "--sums", sums, "--save", snapshot], cwd=work, check=True)
    rows = json.loads(snapshot.read_text())["rows"]
    if (len(rows) != len(CHECKS) or {r["name"]: r["ck"] for r in rows} !=
            {f"wire.bench_{k}": v for k, v in CHECKS.items()}):
        raise ValueError("unexpected benchmark cases or checksums")
    for row in rows:
        if len(row["batch_ns"]) != 15 or row["ips"] <= 0:
            raise ValueError("incomplete measurements")
        print(snapshot.stem, row["name"], row["allocs"], "allocations", row["heap_bytes"], "bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--candidate", type=Path, default=HERE.parents[2])
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    for name in ("baseline", "candidate"):
        run(getattr(args, name), args.output.resolve() / (name + ".jsonl"))
