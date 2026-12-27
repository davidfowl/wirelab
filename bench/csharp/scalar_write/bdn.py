"""Benchmark the real nonblocking writer on a drained loopback socket."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from .build import HERE, digest

ORDER = ("stock", "scalar", "scalar", "stock")
OPERATIONS = 16384


def capture(tree, root):
    shutil.copyfile(HERE / "Bench.cs.in", tree / "Bench.cs")
    shutil.copyfile(HERE / "Bench.csproj.in", tree / "Bench.csproj")
    dll = tree / "Http11.dll"
    shutil.copyfile(root / "stock/Http11.dll", dll)
    app = tree / "app"
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q",
                    "-o", app], cwd=tree, check=True, stdout=sys.stderr)
    for i, arm in enumerate(ORDER, 1):
        library = root / arm / dll.name
        shutil.copyfile(library, app / dll.name)
        folder = tree / str(i)
        print(i, arm, file=sys.stderr)
        subprocess.run(["dotnet", app / "Bench.dll", "--inProcess", "--filter", "*",
                        "--warmupCount", "3", "--iterationCount", "5", "--invocationCount", str(OPERATIONS),
                        "--outliers", "DontRemove", "--exporters", "json", "--artifacts", folder],
                       cwd=tree, check=True, stdout=sys.stderr, timeout=120)
        if digest(library) != digest(app / dll.name):
            raise ValueError("library changed")
        report, = (folder / "results").glob("*-compressed.json")
        for b in json.loads(report.read_text())["Benchmarks"]:
            work = [m for m in b["Measurements"] if m["IterationStage"] == "Actual"
                    and m["IterationMode"] == "Workload"]
            if (len(work) != 5 or any(m["Operations"] != OPERATIONS for m in work)
                    or b["Memory"]["TotalOperations"] != OPERATIONS):
                raise ValueError("incomplete measurement")
            print(json.dumps(dict(launch=i, arm=arm, size=int(b["Parameters"].split("=")[1]),
                                  driver=digest(app / "Bench.dll"), library=digest(library),
                                  operations=OPERATIONS, allocated=b["Memory"]["BytesAllocatedPerOperation"],
                                  ns=[m["Nanoseconds"] for m in work])), flush=True)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        capture(Path(folder).resolve(), Path(sys.argv[1]).resolve())
