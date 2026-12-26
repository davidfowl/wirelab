"""Measure held chunk storage in disposable builds and check the CSV with Lean."""
import argparse
import csv
import hashlib
import io
from itertools import product
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SHAPES = ["chunk", "fixed", "borrow"]
HEADER = "shape,payload,cancel,caller_bytes,held_pool_bytes,rented_bytes,early_returns,final_returns,successors"


def change(path, old, new, count=1):
    source = path.read_text()
    if source.count(old) != count:
        raise ValueError(f"Expected {count} occurrences of {old}")
    path.write_text(source.replace(old, new, 1))


def revert(lib: Path):
    """Reconstruct the pre-alignment writer in a disposable src/csharp copy."""
    if lib.resolve() == (ROOT / "src/csharp").resolve():
        raise ValueError("Expected a private library copy")
    change(lib / "HttpResponseBody.cs", "buffer.Fill(length, writer, chunked);",
           "buffer.Fill(length, writer);")
    path = lib / "ResponseBuffer.cs"
    change(path, "Fill(int length, ResponseBodyWriter writer, bool chunked)",
           "Fill(int length, ResponseBodyWriter writer)")
    change(path, "Span<byte> destination = Reserve(checked(length + (chunked ? 2 : 0)))[..length];",
           "Span<byte> destination = Reserve(length);")


def capture(work, mode, folder):
    shutil.copy(ROOT / "global.json", work)
    lib = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("obj", "bin"))
    if mode == "early":
        change(lib / "HttpResponseBody.cs",
               "await WriteSegmentAsync(destination, buffer.Written, link);",
               """var operation = WriteSegmentAsync(destination, buffer.Written, link);
                    buffer.Dispose();
                    await operation;""", 2)
    elif mode == "stock":
        revert(lib)
    elif mode != "aligned":
        raise ValueError(f"Unknown mode {mode}")
    app = work / "bench/csharp"
    app.mkdir(parents=True)
    shutil.copy(HERE.parent / "AllocationProbe.csproj", app)
    for file in HERE.glob("*.cs.in"):
        shutil.copy(file, app / file.stem)
    subprocess.run(["dotnet", "build", "-c", "Release", "-v:q", f"-p:PathMap={work}=/src"],
                   cwd=app, check=True, timeout=180)
    output = app / "bin/Release/net11.0"
    result = subprocess.run(["dotnet", output / "AllocationProbe.dll"], cwd=app,
                            capture_output=True, text=True, timeout=120)
    if mode == "early":
        if result.returncode != 2 or not result.stderr.startswith("Expected one live rental "):
            raise AssertionError(result.stdout + result.stderr)
        (folder / "early.txt").write_text(result.stderr)
    elif result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    else:
        (folder / f"{mode}.csv").write_text(result.stdout)
    record = {name: hashlib.sha256((output / name).read_bytes()).hexdigest()
              for name in ("Http11.dll", "AllocationProbe.dll")}
    record["capture"] = digest(folder, mode)
    return record


def digest(folder, mode):
    name = "early.txt" if mode == "early" else f"{mode}.csv"
    return hashlib.sha256((folder / name).read_bytes()).hexdigest()


def statements(data, aligned):
    if data.splitlines()[0] != HEADER:
        raise ValueError("Wrong columns")
    rows = list(csv.reader(io.StringIO(data)))[1:]
    expected = product(SHAPES, range(65528, 65532), (1, 0))
    for row, key in zip(rows, expected, strict=True):
        shape, *numbers = row
        n, cancel, caller, held, rented, early, final, replies = map(int, numbers)
        if (shape, n, cancel) != key or replies != (0 if cancel else 8):
            raise ValueError(f"Unexpected schedule or successor count {row}")
        counts = [SHAPES.index(shape), n, caller, held, rented, early, final]
        if min(counts) < 0:
            raise ValueError("Negative count")
        args = " ".join(map(str, counts))
        yield f"example : ChunkCapacity.agrees {str(aligned).lower()} {args} = true := by decide"


def replay(folder):
    info = json.loads((folder / "builds.json").read_text())
    if not re.fullmatch(r"11\.0\.\d+", info["sdk"]):
        raise ValueError("Missing .NET 11 SDK")
    modes = ["stock", "aligned", "early"]
    for mode in modes:
        for name in ("Http11.dll", "AllocationProbe.dll"):
            if not re.fullmatch("[0-9a-f]{64}", info[mode][name]):
                raise ValueError(f"Missing digest for {mode}/{name}")
    if len({info[m]["Http11.dll"] for m in modes}) != len(modes):
        raise ValueError("Expected three different library builds")
    error = re.fullmatch(r"Expected one live rental ([0-9]{1,10}) \(65536 bytes\)\n",
                         (folder / "early.txt").read_text())
    if not error or int(error[1]) > 2147483647:
        raise ValueError("Missing negative control")
    for mode in modes:
        if info[mode]["capture"] != digest(folder, mode):
            raise ValueError(f"Capture mismatch for {mode}")
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        proof = (HERE / "ChunkCapacity.lean").read_text()
        for mode in ("stock", "aligned"):
            data = (folder / f"{mode}.csv").read_text()
            proof += "\n" + "\n".join(statements(data, mode == "aligned")) + "\n"
        (work / "Observed.lean").write_text(proof)
        result = subprocess.run(["lean", "Observed.lean"], cwd=work, timeout=120,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                env=dict(os.environ, LEAN_PATH=str(work)))
        if result.returncode:
            print(result.stdout)
            result.check_returncode()
        if "sorryAx" in result.stdout:
            raise ValueError("Unchecked proof")
        print(result.stdout, end="")
    print("48 waves checked, early return caught")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    option = parser.add_mutually_exclusive_group(required=True)
    option.add_argument("--keep", type=Path)
    option.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.keep:
        args.keep.mkdir(parents=True)
        info = {"sdk": subprocess.check_output(["dotnet", "--version"], text=True).strip()}
        for mode in ("stock", "aligned", "early"):
            with tempfile.TemporaryDirectory() as name:
                info[mode] = capture(Path(name), mode, args.keep)
        (args.keep / "builds.json").write_text(json.dumps(info, indent=2) + "\n")
    replay(args.keep or args.replay)
