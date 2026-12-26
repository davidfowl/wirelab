"""Replay fixed-build trials and verify assembly identities across all jobs."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "control"))
import replay
from report import benchmark

ORDER = ("stock", "slice", "slice", "stock")


def verify_processes(folder):
    builds = {}
    reference = None
    for name in ("first", "repeat"):
        root = folder / name
        replay.read(root)
        host = json.loads((root / "host.json").read_text())
        if reference is not None and reference != host:
            raise ValueError("changed process settings across repetitions")
        reference = host
        with (root / "runs.jsonl").open() as stream:
            for row in map(json.loads, stream):
                label = "slice" if row["arm"] == "slice" else "stock"
                identity = {key: row[key] for key in ("driver", "library")}
                if identity != builds.setdefault(label, identity):
                    raise ValueError("changed assembly across repetitions")
    return builds, reference


def verify_jobs(folder, builds, host):
    metadata = json.loads((folder / "jobs.json").read_text())
    if metadata["environment"] != {"DOTNET_TieredCompilation": "0", "DOTNET_PROCESSOR_COUNT": "2"}:
        raise ValueError("changed job environment")
    if metadata["options"] != ["--filter", "*absolute*", "*links*", "*escaped*", "*long-target*",
                               "--inProcess", "--warmupCount", "3", "--iterationCount", "5",
                               "--iterationTime", "150", "--exporters", "json"]:
        raise ValueError("changed BenchmarkDotNet options")
    results = []
    for index, (arm, job) in enumerate(zip(ORDER, metadata["jobs"], strict=True), 1):
        if job["arm"] != arm or any(job[key] != value for key, value in builds[arm].items()):
            raise ValueError("job order or assembly mismatch")
        raw = (folder / f"{index}-{arm}.json.gz").read_bytes()
        if hashlib.sha256(raw).hexdigest() != job["sha256"]:
            raise ValueError("changed BenchmarkDotNet report")
        data = gzip.decompress(raw)
        report = json.loads(data)
        info = report["HostEnvironmentInfo"]
        if (info["BenchmarkDotNetVersion"] != "0.16.0-preview.2" or
                info["DotNetCliVersion"] != host["sdk"] or
                not info["RuntimeVersion"].startswith(".NET 11.") or
                info["Configuration"] != "RELEASE"):
            raise ValueError("unexpected SDK, runtime or configuration")
        for row in report["Benchmarks"]:
            if not all(setting in row["DisplayInfo"] for setting in (
                    "Toolchain=InProcessEmitToolchain", "IterationCount=5,",
                    "IterationTime=150ms", "WarmupCount=3)")):
                raise ValueError("unexpected BenchmarkDotNet job")
        # Use the existing reader to check all four workloads, untrimmed
        # measurement counts and per-operation timing and allocations.
        with TemporaryDirectory() as temp:
            path = Path(temp) / "report.json"
            path.write_bytes(data)
            results.append(benchmark(path))
    return results


def check(folder):
    builds, host = verify_processes(folder)
    jobs = verify_jobs(folder, builds, host)
    for name in ("first", "repeat"):
        replay.report(folder / name)
    print("BenchmarkDotNet B/op and median raw us/op", *ORDER)
    for case in replay.CASES:
        print(case, *(f"{job[case][0]}/{job[case][1]:.3f}" for job in jobs))


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results")
