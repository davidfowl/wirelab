"""Retain untrimmed BenchmarkDotNet workload measurements for the throwing handler."""
import hashlib
import json
import math
from statistics import median
import subprocess

ORDER = ("stock", "utf8", "utf8", "stock")
ARGS = ("--filter", "*handler*", "--inProcess", "--warmupCount", "3",
        "--iterationCount", "5", "--iterationTime", "150", "--exporters", "json")
STAGES = [("Warmup", i) for i in range(1, 4)] + [("Actual", i) for i in range(1, 6)]


def capture(apps, out):
    from run import invoke

    rows = []
    for index, build in enumerate(ORDER, 1):
        print("BenchmarkDotNet handler", index, build, flush=True)
        app = apps[build]
        artifacts = app.parent / f"handler-{index}"
        result = invoke(app, *ARGS, "--artifacts", str(artifacts), text=True,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(result.stdout[-3000:])
        path, = (artifacts / "results").glob("*-report-full-compressed.json")
        data = json.loads(path.read_text())
        case, = data["Benchmarks"]
        if (case["Method"], case["Parameters"]) != ("Serve", "Scenario=handler"):
            raise ValueError("filter selected a different benchmark")
        # BDN's Result stage can discard outliers and subtract overhead.
        measurements = [m for m in case["Measurements"] if m["IterationMode"] == "Workload"
                        and m["IterationStage"] in ("Warmup", "Actual")]
        hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in (app, app.with_name("Http11.dll"))}
        rows.append(dict(index=index, build=build, hashes=hashes, host=data["HostEnvironmentInfo"],
                         job=case["DisplayInfo"], memory=case["Memory"], measurements=measurements))
    validate(rows)
    with (out / "bdn.json").open("x") as file:
        json.dump(rows, file, indent=2)
        file.write("\n")


def validate(rows):
    stock, utf8 = (row["hashes"] for row in rows[:2])
    if stock["ErrorWrites.dll"] != utf8["ErrorWrites.dll"] or stock["Http11.dll"] == utf8["Http11.dll"]:
        raise ValueError("expected one driver and distinct server libraries")
    host = rows[0]["host"]
    if (host["BenchmarkDotNetVersion"] != "0.16.0-preview.2" or host["Configuration"] != "RELEASE"
            or not host["RuntimeVersion"].startswith(".NET 11.") or not host["DotNetCliVersion"].startswith("11.")):
        raise ValueError("unexpected host")
    job = rows[0]["job"]
    if not all(s in job for s in ("ErrorWrites.Serve:", "Toolchain=InProcessEmitToolchain",
                                  "IterationCount=5,", "IterationTime=150ms,", "WarmupCount=3)", "[Scenario=handler]")):
        raise ValueError("unexpected job")
    results = []
    for i, (key, row) in enumerate(zip(ORDER, rows, strict=True), 1):
        if (row["index"] != i or row["build"] != key or row["host"] != host or row["job"] != job
                or row["hashes"] != (stock if key == "stock" else utf8)):
            raise ValueError(f"inconsistent launch {i}")
        memory = row["memory"]
        allocated, count = memory["BytesAllocatedPerOperation"], memory["TotalOperations"]
        if any(type(value) is not int or value <= 0 for value in (allocated, count)):
            raise ValueError("invalid allocation or count")
        times = []
        for (stage, index), m in zip(STAGES, row["measurements"], strict=True):
            ns = m["Nanoseconds"]
            if (m["IterationMode"] != "Workload" or m["IterationStage"] != stage
                    or m["IterationIndex"] != index or m["LaunchIndex"] != 0 or m["Operations"] != count
                    or type(ns) not in (int, float) or not math.isfinite(ns) or ns <= 0):
                raise ValueError(f"invalid launch {i} {stage} iteration {index}")
            if stage == "Actual":
                times.append(ns / count / 1000)
        results.append((key, allocated, median(times)))
    return results


def report(out):
    rows = json.loads((out / "bdn.json").read_text())
    print("BDN handler, allocated B/op, median untrimmed workload us/op")
    for build, allocated, elapsed in validate(rows):
        print(build, allocated, f"{elapsed:.3f}")
