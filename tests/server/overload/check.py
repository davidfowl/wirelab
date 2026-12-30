"""Compare one pressure transition per input line with the executable Lean spec."""
import argparse
import hashlib
import json
from itertools import product
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
POLICY = (600, 800, 950, 3)
# Sequence specified independently of Lean. A warm reading breaks the
# first recovery. Missing telemetry releases only the adaptive restriction.
PATH = [
    (799, 0, 0, 0), (800, 0, 1, 0), (0, 950, 2, 0), (800, 0, 2, 0),
    (600, 0, 2, 1), (0, 600, 2, 2), (0, 601, 2, 0), (600, 0, 2, 1),
    (0, 600, 2, 2), (600, 600, 0, 0), (950, 10, 2, 0), (1001, 999, 0, 0),
    (0, 800, 1, 0), (1, 1, 1, 1), (2, 2, 1, 2), (0, 0, 0, 0),
]


def cases():
    mode = count = 0
    for cpu, memory, next_mode, next_count in PATH:
        yield (*POLICY, mode, count, cpu, memory)
        mode, count = next_mode, next_count

    for low, drain, refuse, required in (POLICY, (0, 1, 2, 1), (1, 500, 1000, 2),
                                         (998, 999, 1000, 65535), (100, 400, 700, 17)):
        values = {0, 1000, 1001, 65536}
        for limit in (low, drain, refuse):
            values.update((max(0, limit - 1), limit, limit + 1))
        counts = {0, 1, required - 1, max(0, required - 2), required, 65536}
        for mode, count in product(range(4), sorted(counts)):
            for cpu, memory in product(sorted(values), repeat=2):
                yield low, drain, refuse, required, mode, count, cpu, memory

    for bad in [(800, 800, 950, 3), (600, 950, 950, 3), (800, 600, 950, 3),
                (600, 950, 800, 3), (600, 800, 1001, 3), (600, 800, 950, 0),
                (600, 800, 950, 65536)]:
        yield *bad, 0, 0, 0, 0
        yield *bad, 0, 0, 1001, 0


def check_vigil(rows, expected):
    command = [ROOT / "vigil/bin/vigil", "vectors", ROOT / "spec/vigil/overload.vigil", "--fn", "sample"]
    lines = subprocess.check_output(command, text=True, timeout=60).splitlines()
    for line, row, result in zip(lines, rows[:len(PATH)], expected[:len(PATH)], strict=True):
        _, _, _, _, mode, count, cpu, memory = row
        want = {"fn": "sample", "in": [[mode, count], cpu, memory], "out": list(map(int, result.split()))}
        if json.loads(line) != want:
            raise ValueError(f"Vigil sequence disagrees with Lean at {row}: {line}")
    print("Vigil", len(lines), "transitions agree with the recovery sequence", flush=True)


def build(work, language, change=None):
    folder = work / language
    shutil.copytree(HERE / language, folder, ignore=shutil.ignore_patterns("bin", "obj", ".blood", "bazel-*"))
    if language == "csharp":
        shutil.copy(ROOT / "src/csharp/Pressure.cs", folder)
    if language == "blood":
        shutil.copy(ROOT / "src/blood/pressure.blood", folder)
    if change:
        name, before, after = change
        source = folder / name
        code = source.read_text()
        if code.count(before) != 1:
            raise ValueError(f"control moved in {name}")
        source.write_text(code.replace(before, after))
    if language == "csharp":
        command = ["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"]
        run = ["dotnet", folder / "bin/Release/net11.0/Pressure.dll"]
        shutil.copy(ROOT / "global.json", folder)
    elif language == "blood":
        command = ["blood", "build", "-o", "pressure"]
        run = [folder / "pressure"]
    else:
        command = ["rustc", "--edition=2024", "-D", "warnings", "main.rs", "-o", "pressure"]
        run = [folder / "pressure"]
    subprocess.run(command, cwd=folder, check=True, timeout=180)
    return run


def evaluate(command, rows):
    data = "".join(" ".join(map(str, row)) + "\n" for row in rows)
    output = subprocess.check_output(command, input=data, text=True, timeout=120).splitlines()
    if len(output) != len(rows):
        raise ValueError(f"{command[0]} returned {len(output)} lines for {len(rows)} inputs")
    return output


def compare(name, command, rows, expected):
    for row, want, got in zip(rows, expected, evaluate(command, rows), strict=True):
        if got != want:
            raise ValueError(f"{name} {row}: expected {want}, got {got!r}")
    print(name, len(rows), "rows agree with Lean, including", expected.count("invalid"), "invalid inputs", flush=True)


def check_control(label, changed):
    if evaluate(changed, [(*POLICY, 0, 0, 950, 10)]) != ["1 0"]:
        raise ValueError(f"{label} did not demonstrate the intended equality error")
    print(label, "caught drain instead of refusal at the threshold", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verdict", type=Path, help="also run the native pressure.verdict")
    parser.add_argument("--changed-verdict", type=Path, help="also check the native equality control")
    args = parser.parse_args()
    if args.changed_verdict and not args.verdict:
        parser.error("--changed-verdict needs --verdict")
    rows = list(cases())
    expected = evaluate(["lean", "-DwarningAsError=true", "--run", ROOT / "lean/Overload.lean"], rows)
    for row, result in zip(rows, expected, strict=True):
        low, drain, refuse, n, mode, streak, _, _ = row
        valid = (low < drain < refuse <= 1000 and 1 <= n <= 65535 and mode <= 2
                 and streak < n and (mode != 0 or streak == 0))
        if valid != (result != "invalid"):
            raise ValueError(f"unexpected validity for {row}: {result}")
    if expected[:len(PATH)] != [f"{mode} {n}" for _, _, mode, n in PATH]:
        raise ValueError("Lean disagrees with the specified recovery sequence")
    check_vigil(rows, expected)
    if args.verdict:
        binary = args.verdict.resolve(strict=True)
        print("Native Rattle verdict SHA-256", hashlib.sha256(binary.read_bytes()).hexdigest())
        compare("Native Rattle", [binary], rows, expected)
        if args.changed_verdict:
            changed = args.changed_verdict.resolve(strict=True)
            print("Changed Rattle verdict SHA-256", hashlib.sha256(changed.read_bytes()).hexdigest())
            check_control("Native Rattle", [changed])

    # A compile error, crash, or arbitrary output is never a successful control.
    changes = {
        "csharp": ("Pressure.cs", "peak >= limits.Refuse", "peak > limits.Refuse"),
        "blood": ("pressure.blood", "peak >= t.refuse", "peak > t.refuse"),
        "rattle": ("pressure.rs", "peak >= limits.refuse", "peak > limits.refuse"),
    }
    for language, change in changes.items():
        label = "Rust compatibility" if language == "rattle" else language
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            compare(label, build(work, language), rows, expected)
            changed = build(work / "changed", language, change)
            check_control(label, changed)


if __name__ == "__main__":
    main()
