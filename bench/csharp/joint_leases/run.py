"""Observe joint request and response storage on disposable .NET 11 builds."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from bench.csharp.held_chunks.run import ROOT, change

HERE = Path(__file__).parent.resolve()
HELD = HERE.parent / "held_chunks"
FAILURES = {"refund": "Wrong request credit at write1",
            "separate": "Wrong request credit at full",
            "return": "Expected one live rental "}
HEADER = "wave,step,available,held,rented,returned,successors,small,large"


def setup(work):
    shutil.copy(ROOT / "global.json", work)
    lib = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    app = work / "bench/csharp"
    app.mkdir(parents=True)
    shutil.copy(HELD.parent / "AllocationProbe.csproj", app)
    for source in (HELD / "Rentals.cs.in", HELD / "HeldStream.cs.in",
                   HERE / "Program.cs.in", HERE / "Probe.cs.in"):
        shutil.copy(source, app / source.stem)
    stream = app / "HeldStream.cs"
    change(stream, "bool chunked, byte value)", "bool chunked, byte value, bool chunks)")
    change(stream, "static readonly byte[] Input", "readonly byte[] Input")
    change(stream, r'"GET /first HTTP/1.1\r\nHost: a\r\n\r\nGET /next',
           r'''"POST /first HTTP/1.1\r\nHost: a\r\n" +
        (chunks ? "Transfer-Encoding: chunked\r\n\r\n1\r\nx\r\n0\r\n\r\n" : "Content-Length: 1\r\n\r\nx") +
        "GET /next''')
    return app, lib


def mutate(lib, mode):
    if mode == "refund":
        change(lib / "Server.cs", "reservation.Release(PendingApplication);", "reservation.Release(null);")
    elif mode == "separate":
        change(lib / "ServerApplication.cs", "options.BodyBudget ?? new(options.MaxBufferedBodyBytes)",
               "new(options.MaxBufferedBodyBytes)")
    elif mode == "return":
        change(lib / "HttpResponseBody.cs", "await WriteSegmentAsync(destination, buffer.Written, link);",
               """var operation = WriteSegmentAsync(destination, buffer.Written, link);
                    buffer.Dispose();
                    await operation;""", 2)
    elif mode != "stock":
        raise ValueError(mode)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def capture(folder):
    folder.mkdir()
    builds = {}
    for mode in ("stock", *FAILURES):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            app, lib = setup(work)
            mutate(lib, mode)
            subprocess.run(["dotnet", "build", "-c", "Release", "-v:q", "--disable-build-servers",
                            f"-p:PathMap={work}=/src"], cwd=app, check=True, timeout=180)
            out = app / "bin/Release/net11.0"
            builds[mode] = dict(driver=digest(out / "AllocationProbe.dll"), library=digest(out / "Http11.dll"))
            result = subprocess.run(["dotnet", "AllocationProbe.dll"], cwd=out, text=True,
                                    capture_output=True, timeout=60)
            if mode == "stock":
                if result.returncode:
                    raise ValueError(result.stdout + result.stderr)
                (folder / "results.csv").write_text(result.stdout)
            elif result.returncode != 2 or not result.stderr.startswith(FAILURES[mode]):
                raise ValueError(result.stdout + result.stderr)
            print(mode, "accepted" if not result.returncode else "rejected", flush=True)
    (folder / "builds.json").write_text(json.dumps(builds, indent=2) + "\n")


def steps():
    order = [1, 0, 2, 5, 7, 6, 4, 3]
    canceled = [1, 2, 4, 7]
    for wave in range(4):
        sizes = [65528 + ((i // 2 + wave) % 2 if wave < 2 else wave - 2) for i in range(8)]
        yield wave, "full", sizes, [], [], []
        yield wave, "cancel", sizes, canceled, [], []
        writes, finished = [], []
        for i in order:
            writes.append(i)
            if i not in canceled:
                finished.append(i)
            yield wave, f"write{i}", sizes, canceled, writes.copy(), finished.copy()
        for i in reversed(order):
            if i in canceled:
                finished.append(i)
                yield wave, f"producer{i}", sizes, canceled, writes.copy(), finished.copy()


def claims(path):
    with path.open(newline="") as stream:
        rows = csv.reader(stream)
        if next(rows) != HEADER.split(","):
            raise ValueError("wrong CSV header")
        for row, (wave, step, sizes, canceled, writes, finished) in zip(rows, steps(), strict=True):
            if row[:2] != [str(wave), step] or not all(s.isascii() and s.isdecimal() for s in row[2:]):
                raise ValueError("wrong schedule or counter")
            available, held, rented, returned, successors, small, large = map(int, row[2:])
            if rented != sum(65536 if n == 65528 else 131072 for n in sizes) or held + returned != rented:
                raise ValueError("incorrect rental balance")
            if (small, large) != (200 if available else 503, 200 if available >= 1024 else 503):
                raise ValueError("admission disagrees with credit")
            yield (f"example : Joint.splitAgrees {sizes} {canceled} {writes} {finished} "
                   f"{available} {held} {successors} := by decide")


def prove(statements):
    with tempfile.TemporaryDirectory() as tmp:
        source = (HERE / "Joint.lean").read_text() + "\n" + "\n".join(statements) + "\n"
        Path(tmp, "Observed.lean").write_text(source)
        result = subprocess.run(["lean", "Observed.lean"], cwd=tmp, capture_output=True,
                                text=True, timeout=120)
        if result.returncode or "sorryAx" in result.stdout:
            raise ValueError((result.stdout + result.stderr)[-1200:])


def replay(folder):
    data = json.loads((folder / "builds.json").read_text())
    if set(data) != {"stock", *FAILURES} or len({b["driver"] for b in data.values()}) != 1 or \
            len({b["library"] for b in data.values()}) != 4:
        raise ValueError("expected one driver and four libraries")
    for item in data.values():
        if set(item) != {"driver", "library"} or any(
                len(x) != 64 or set(x) - set("0123456789abcdef") for x in item.values()):
            raise ValueError("wrong build hash")
    statements = list(claims(folder / "results.csv"))
    prove(statements)
    print("Lean checked", len(statements), "snapshots across four waves")


def compare(captured, reference=HERE):
    # A structurally valid manifest can still assign a digest to the wrong arm.
    for file in ("builds.json", "results.csv"):
        if (captured / file).read_bytes() != (reference / file).read_bytes():
            raise ValueError(f"fresh {file} differs from the reference")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--reproduce", action="store_true",
                      help="rebuild and require the checked-in observations and digest assignments")
    mode.add_argument("--replay", type=Path, default=HERE)
    args = parser.parse_args()
    if args.reproduce:
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "capture"
            capture(fresh)
            replay(fresh)
            compare(fresh)
            print("Exact build and result match")
    else:
        if args.capture:
            capture(args.capture)
        replay(args.capture or args.replay)
