"""Native Blood registration and warmed response encoding. No network I/O."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


def register(count, size):
    entries = ", ".join(
        f'Endpoint<FixedProbe> {{ method: "GET", path: "/{i}", handler: FixedProbe {{ size: {size} }} }}'
        for i in range(count)
    )
    return f"let .Some(app) = endpoints<FixedProbe>([{entries}], 0) else {{ return 0 }}"


def source(trial):
    checks = {}
    code = f"""
namespace wire

// A deterministic wall clock keeps Date formatting in the writer.
priv layer ProbeClock(stamp: std.time.Timestamp): std.sys.Clock {{
    fn now() -> u64 {{ 0 }}
    fn wall() -> std.time.Timestamp {{ stamp }}
    fn zone_offset(_t: std.time.Timestamp) -> i64 fails {{ std.sys.IoError }} {{ 0 }}
    fn sleep(_d: std.time.Duration) {{ assert false }}
}}

@derive(Copy)
priv struct FixedProbe {{ size: u64 }}

impl ProjectedHandler for FixedProbe {{
    fn prepare_text(app: Self) -> Option<str> {{
        if app.size == 0 {{ return .Some("") }}
        if app.size == 4096 {{ return .Some("{'x' * 4096}") }}
        .Some("abcdefghijklmnop")
    }}
    fn handle(_app: Self, _req: ProjectedRequest, mut _res: Response) {{}}
}}
"""
    for count in (1, 4):
        key = f"bench_register_{count}"
        body = "response.body" if trial else "body"
        code += f"""
pub fn {key}(mut b: std.perf.Bencher) -> u64 {{
    let n: u64 = 0
    while b.step() {{
        {register(count, 16)}
        n = (app.table.replies.len() + app.table.replies[{count-1}].{body}.len()).black_box()
    }}
    n
}}
"""
        checks[key] = count + 16
    for case, size in [("empty", 0), ("small", 16), ("head", 16), ("close", 16),
                       ("large", 4096), ("ordinary", 16)]:
        key = f"bench_encode_{case}"
        setup = register(1, size)
        reply = "app.table.replies[0]"
        if case == "ordinary":
            setup = 'let res = Response { text: "abcdefghijklmnop" }'
            reply = "res, .None" if trial else "res"
        elif trial:
            setup += "\n        let ordinary = Response {}"
            reply = f"ordinary, .Some({reply})"
        head, close = case == "head", case == "close"
        # The candidate changes encode_response. Today the content comes on its own.
        call = f"encode_response(mut tx, mut tail, {reply}" if trial else f"encode_with(mut tx, mut tail, {reply}, {reply}.body.view_of()"
        mode = ".SeparateBody" if case == "large" else ".Buffered"
        # Check the complete encoded buffer, including Date, after each batch.
        suffix = "Connection: close\r\n" if close else ""
        suffix += f"Content-Length: {size}\r\n\r\n"
        if not head and case != "large":
            suffix += "abcdefghijklmnop"[:size]
        expected = "HTTP/1.1 200 OK\r\nDate: Thu, 01 Jan 1970 00:00:00 GMT\r\n" + suffix
        checks[key] = len(expected)
        code += f"""
pub fn {key}(mut b: std.perf.Bencher) -> u64 {{
    provide {{ ProbeClock(std.time.Timestamp {{ ns: 0 }}) }} {{
        {setup}
        let tx = std.bytes.Bytes.with_capacity(1024)
        let tail = std.bytes.Bytes.new()
        let n: u64 = 0
        while b.step() {{
            let result = {call},
                {str(head).lower()}, {str(close).lower()}, false, false, "")
            if !(result is {mode}) || tail.len() != 0 {{ return 0 }}
            n = tx.len().black_box()
        }}
        if !std.bytes.eq(tx.view_of(), b{json.dumps(expected)}) {{ return 0 }}
        return n
    }}
}}
"""
    return code, checks


def probe(root, output, trial):
    code, checks = source(trial)
    with TemporaryDirectory() as folder:
        work = Path(folder)
        for path in (root / "src/blood").glob("*.blood"):
            if path.is_file():
                shutil.copyfile(path, work / path.name)
        (work / "probe.blood").write_text(code)
        (work / "checks.tsv").write_text("".join(f"{k}\t{v}\n" for k, v in checks.items()))
        subprocess.run(["blood", "bench", "--samples", "10", "--min-ms", "120",
                        "--warmup-ms", "40", "--sums", "checks.tsv", "--save", "run.json"],
                       cwd=work, check=True)
        data = (work / "run.json").read_text()
        rows = json.loads(data)["rows"]
        if {r["name"]: r["ck"] for r in rows} != {"wire." + k: v for k, v in checks.items()}:
            raise RuntimeError("unexpected response checksums")
        output.write_text(data)
        for row in rows:
            print(row["name"], row["allocs"], row["heap_bytes"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("trial", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    probe(args.baseline, args.output / "before.json", False)
    probe(args.trial, args.output / "after.json", True)
