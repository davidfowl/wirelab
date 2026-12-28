"""Replay terminal response writes on the checked native Rattle executable."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MODEL = ROOT / "vigil/models/writer_retry.vigil"
CASES = (("zero", "empty"), ("late", "empty"), ("zero", "data"), ("late", "data"))


def render(output):
    rows = [line.split() for line in output.splitlines() if line.startswith("writer-")]
    if len(rows) != 2 * len(CASES):
        raise ValueError("expected producer and exchange results for both faults in both retry orders")
    lines = []
    for scenario, (fault, order) in enumerate(CASES, 1):
        retry, end = rows[2 * scenario - 2:2 * scenario]
        if retry[:3] != ["writer-retry", fault, order] or end[:3] != ["writer-end", fault, order]:
            raise ValueError("missing or reordered writer marks")
        first, empty, data, extra = map(int, retry[3:])
        tail, successor, transport, timeout = map(int, end[3:])
        if (transport, timeout) not in ((1, 0), (0, 1)):
            raise ValueError("expected exactly one terminal outcome")
        attempts = (("empty", empty), ("data", data))
        if order == "data":
            attempts = attempts[::-1]
        marks = (("first", first), *attempts, ("extra", extra),
                 ("tail", tail), ("successor", successor), ("reported", transport + 2 * timeout))
        lines.extend([f'trace "Rattle {fault} {order} first"', f"  from scenario {scenario} seed 0", "  expect holds"])
        lines.extend(f"  {key}({value}) {tick}" for tick, (key, value) in enumerate(marks))
    return "\n".join(lines) + "\n"


def judge(trace):
    with TemporaryDirectory() as folder:
        path = Path(folder) / "writer.trace"
        path.write_text(trace)
        result = subprocess.run([ROOT / "vigil/bin/vigil", "judge", MODEL, path, "--unit", "ms"],
                                capture_output=True, text=True, timeout=30)
    if result.returncode or result.stdout.count("ok   ") != len(CASES) or "not judged" in result.stdout:
        raise ValueError(result.stdout + result.stderr)
    return result.stdout


def run(binary):
    binary = binary.resolve(strict=True)
    data = binary.read_bytes()
    if data != binary.with_suffix(".verdict").read_bytes():
        raise ValueError("handler_checks differs from its native verdict")
    print(binary.name, sha256(data).hexdigest(), flush=True)
    return subprocess.run([binary, "--server-write-budget"], capture_output=True, text=True, timeout=60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / "src/rattle/bazel-bin/handler_checks")
    parser.add_argument("--broken", type=Path, help="native control without the terminal write guard")
    args = parser.parse_args()
    result = run(args.binary)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    print(result.stdout, end="")
    marks = render(result.stdout)
    print(judge(marks), end="")
    recorded = (ROOT / "vigil/traces/writer_retry.trace").read_text()
    if marks != "".join(line for line in recorded.splitlines(True) if line.strip() and not line.startswith("--")):
        raise ValueError("live retry marks differ from the checked-in traces")
    if args.broken:
        control = run(args.broken)
        if (not control.returncode or "empty retry after zero" not in control.stderr or
                "writer-retry zero empty 1 1 1 1" not in control.stdout.splitlines()):
            raise RuntimeError("missing retry failure: " + control.stdout + control.stderr)
        print("Caught the missing failed-state check on the empty retry")
