"""Two fresh-process repetitions followed by four in-process BenchmarkDotNet jobs."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "control"))
from capture import digest, measure, prepare, prior


def identities(apps):
    return {label: dict(driver=digest(app / prior.DRIVER), library=digest(app / "Http11.dll"))
            for label, app in apps.items()}


def collect(work, out):
    if len(os.sched_getaffinity(0)) != 1:
        raise ValueError("select one CPU with taskset")
    out.mkdir()
    stock, variant = prepare(work)
    apps = dict(stock=stock, slice=variant)
    builds = identities(apps)
    if builds["stock"]["driver"] != builds["slice"]["driver"] or (
            builds["stock"]["library"] == builds["slice"]["library"]):
        raise ValueError("expected one driver and two libraries")
    for app in apps.values():
        prior.invoke(app, "check")
    for name in ("first", "repeat"):
        print(name, flush=True)
        measure(stock, variant, out / name)
        if identities(apps) != builds:
            raise ValueError("changed assemblies during timing")

    # The in-process toolchain uses the already loaded assembly. A generated
    # project could rebuild the library and invalidate the comparison.
    options = ["--filter", "*absolute*", "*links*", "*escaped*", "*long-target*",
               "--inProcess", "--warmupCount", "3", "--iterationCount", "5",
               "--iterationTime", "150", "--exporters", "json"]
    environment = dict(DOTNET_TieredCompilation="0", DOTNET_PROCESSOR_COUNT="2")
    records = []
    for index, arm in enumerate(("stock", "slice", "slice", "stock"), 1):
        print("BenchmarkDotNet", index, arm, flush=True)
        artifacts = work / f"bdn-{index}"
        result = prior.invoke(apps[arm], *options, "--artifacts", str(artifacts),
                              env=dict(os.environ, **environment), text=True, stdout=subprocess.PIPE)
        files = list((artifacts / "results").glob("*-report-full-compressed.json"))
        if len(files) != 1 or len(json.loads(files[0].read_bytes())["Benchmarks"]) != 4:
            raise ValueError(result.stdout[-3000:])
        if identities(apps) != builds:
            raise ValueError("changed assemblies during BenchmarkDotNet")
        path = out / f"{index}-{arm}.json.gz"
        path.write_bytes(gzip.compress(files[0].read_bytes(), mtime=0))
        records.append(dict(arm=arm, sha256=digest(path), **builds[arm]))
    (out / "jobs.json").write_text(json.dumps(
        dict(options=options, environment=environment, jobs=records), indent=2) + "\n")


if __name__ == "__main__":
    target, = sys.argv[1:]
    with TemporaryDirectory() as directory:
        collect(Path(directory), Path(target))
