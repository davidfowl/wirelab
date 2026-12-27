"""Compare native Blood field storage at two checkouts without sockets."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

CASES = [
    ("none", "Repeated", 0, 0),
    ("optional_absent", "Optional", 0, 0),
    ("required_empty", "Required", 1, 0),
    ("required_small", "Required", 1, 16),
    ("required_wide", "Required", 1, 4096),
    ("optional_small", "Optional", 1, 16),
    ("repeated", "Repeated", 32, 16),
]

PRELUDE = """
namespace wire

@derive(Copy)
priv struct SlotConsumer {}

impl ProjectedHandler for SlotConsumer {
    fn handle(_app: Self, _req: ProjectedRequest, mut _res: Response) {}
}
"""


def probe(root, output, trial):
    checks = {}
    source = PRELUDE
    selection = "let chosen = policy.selection"
    if "fn selected_headers(policy: Buffered)" in (root / "src/blood/application.blood").read_text():
        selection = "let chosen = selected_headers(policy)"
    elif trial:
        # Original #282 trial kept its slot on Incoming.
        selection = """let single = std.mem.replace<SingleSlot>(mut req.single, SingleSlot {})
        let chosen = chosen_headers(policy.selection, single)"""
    for name, mode, count, size in CASES:
        field = '.Some("X-Trace")' if name != "none" else ".None"
        source += f"""
pub fn bench_{name}(mut b: std.perf.Bencher) -> u64 {{
    let .Some(app) = endpoints<SlotConsumer>([
        Endpoint<SlotConsumer> {{ method: "GET", path: "/", handler: SlotConsumer {{}},
            header: {field}, multiplicity: .{mode} }},
    ], 0) else {{ return 0 }}
    let n: u64 = 0
    while b.step() {{
        let policy = Buffered {{ protocol: "", selection: Handler.projection(app) }}
        let req = Incoming {{ capture: .Message, trailers: std.bytes.Bytes.new(), host: std.bytes.Bytes.new() }}
        if start_line(mut policy, b"GET / HTTP/1.1", mut req) != 0 {{ return 0 }}
        RequestPolicy.select_path(mut policy, req.request)
        if parse_field(mut policy, b"Host: example.org", mut req, false) != 0 {{ return 0 }}
        for _i in 0..{count} {{
            if parse_field(mut policy, b"X-Trace: {'x' * size}", mut req, false) != 0 {{ return 0 }}
        }}
        req.request.authority = std.mem.replace<std.bytes.Bytes>(mut req.host, std.bytes.Bytes.new())
        one_authority(mut req.request)
        {selection}
        if admit_endpoint(chosen, mut req) != 0 {{ return 0 }}
        let values = projected_request(req.request, chosen).selected
        let result = 1 + values.len()
        for i in 0..values.len() {{
            let value = values.value(i)
            result += value.len
            if value.len > 0 {{ result += value[0].to_u64() }}
        }}
        release_endpoint(chosen)
        n = result.black_box()
    }}
    n
}}
"""
        checks[f"bench_{name}"] = 1 + count * (1 + size + (ord("x") if size else 0))
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for path in (root / "src/blood").glob("*.blood"):
            if path.is_file():
                shutil.copyfile(path, work / path.name)
        (work / "probe.blood").write_text(source)
        (work / "checks.tsv").write_text("".join(f"{k}\t{v}\n" for k, v in checks.items()))
        subprocess.run(["blood", "bench", "--samples", "10", "--min-ms", "120",
                        "--warmup-ms", "40", "--sums", "checks.tsv", "--save", output.resolve()],
                       cwd=work, check=True)
    rows = json.loads(output.read_text())["rows"]
    if {r["name"]: r["ck"] for r in rows} != {"wire." + k: v for k, v in checks.items()}:
        raise RuntimeError("unexpected projected field values")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("trial", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    probe(args.baseline, args.output / "before.json", False)
    probe(args.trial, args.output / "after.json", True)
