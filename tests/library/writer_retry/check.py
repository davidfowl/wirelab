"""Judge response writer retries from one WireLab server fixture."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MODEL = ROOT / "spec/vigil/writer_retry.vigil"
TRACES = ROOT / "spec/vigil/traces"
BINARIES = {
    "rattle": ROOT / "src/rattle/bazel-bin/handler_checks",
    "blood": ROOT / "tests/library/blood/checks",
    "csharp": ROOT / "tests/library/csharp/bin/Release/net11.0/Checks.dll",
}
NAMES = {"rattle": "Rattle", "blood": "Blood", "csharp": "C#"}
CASE_COUNT = 4


def render(output, server="rattle"):
    # Stream.WriteAsync has no byte count. Do not label its exception as a zero return.
    failure = "error" if server == "csharp" else "zero"
    cases = ((failure, "empty"), ("late", "empty"), (failure, "data"), ("late", "data"))
    rows = [line.split() for line in output.splitlines() if line.startswith("writer-")]
    if len(rows) != 2 * len(cases):
        raise ValueError("expected producer and exchange results for both faults in both retry orders")
    lines = []
    for scenario, (fault, order) in enumerate(cases, 1):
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
        lines.extend([f'trace "{NAMES[server]} {fault} {order} first"', f"  from scenario {scenario} seed 0", "  expect holds"])
        lines.extend(f"  {key}({value}) {tick}" for tick, (key, value) in enumerate(marks))
    return "\n".join(lines) + "\n"


def judge(trace):
    with TemporaryDirectory() as folder:
        path = Path(folder) / "writer.trace"
        path.write_text(trace)
        result = subprocess.run([ROOT / "vigil/bin/vigil", "judge", MODEL, path, "--unit", "ms"],
                                capture_output=True, text=True, timeout=30)
    if result.returncode or result.stdout.count("every property holds") != CASE_COUNT or "not judged" in result.stdout:
        raise ValueError(result.stdout + result.stderr)
    return result.stdout


def run(binary, server):
    binary = binary.resolve(strict=True)
    if server == "rattle":
        if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
            raise ValueError("handler_checks differs from its native verdict")
        command = [binary, "--server-write-budget"]
    elif server == "blood":
        command = [binary, "--response-writes"]
    else:
        command = ["dotnet", binary, "response-deadline"]
    artifacts = [binary]
    if server == "csharp":
        artifacts.append(binary.with_name("Http11.dll"))
    hashes = [f"{path.name} SHA-256 {sha256(path.read_bytes()).hexdigest()}" for path in artifacts]
    print(*hashes, sep="\n", flush=True)
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    return result, hashes


def replay(binary, server, record):
    result, hashes = run(binary, server)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    print(result.stdout, end="")
    marks = render(result.stdout, server)
    print(judge(marks), end="")
    suffix = "" if server == "rattle" else "_" + server
    archive = TRACES / f"writer_retry{suffix}.trace"
    if record:
        header = "-- Ordinal marks only. No elapsed times.\n"
        archive.write_text(header + "".join(f"-- {line}\n" for line in hashes) + "\n" + marks)
    else:
        recorded = archive.read_text().splitlines(keepends=True)
        if marks != "".join(line for line in recorded if line.strip() and not line.startswith("--")):
            raise ValueError("live retry marks differ from the checked-in traces")


def check_control(binary, server):
    control, _ = run(binary, server)
    if server == "blood":
        source = ROOT / "tests/library/blood/response_writes.blood"
        [line] = [n for n, text in enumerate(source.read_text().splitlines(), 1)
                  if text.strip() == "assert !one && !two"]
        caught = (control.returncode == 101 and "32 response write schedules passed" in control.stdout
                  and "assertion_failed in checks:checks.wire_Handler_for_SegmentApp" in control.stderr
                  and f"response_writes.blood:{line}\n" in control.stderr)
    else:
        if server == "csharp":
            fault, failure = "error", "InvalidDataException: Accepted retry after error"
        else:
            fault, failure = "zero", "empty retry after zero"
        caught = (failure in control.stderr and
                  f"writer-retry {fault} empty 1 1 1 1" in control.stdout.splitlines())
    if not control.returncode or not caught:
        raise RuntimeError("missing retry failure: " + control.stdout + control.stderr)
    print(f"Caught the missing failed-state check in {NAMES[server]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", choices=BINARIES, default="rattle")
    parser.add_argument("--binary", type=Path, help="override the fixture executable or Checks.dll")
    parser.add_argument("--record", action="store_true", help="replace this server's trace after successful judgment")
    parser.add_argument("--broken", type=Path, help="same fixture built without the terminal write guard")
    args = parser.parse_args()
    replay(args.binary or BINARIES[args.server], args.server, args.record)
    if args.broken:
        check_control(args.broken, args.server)
