"""Compare checked endpoint calls with synchronous reads, excluding the socket scheduler."""
from contextlib import ExitStack
from itertools import permutations
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.representations.segments.exchanges import PROBE


def control(work):
    env = dict(os.environ, DOTNET_TieredCompilation="0")
    print("round,order,build,zeros,selected,requests,thread_ns")
    with ExitStack() as stack:
        workers = {name: stack.enter_context(subprocess.Popen(
            ["dotnet", work / build / "Probe.dll", "control"], text=True, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE))
            for name, build in (("before", "before"), ("copy", "before"), ("after", "after"))}
        try:
            for _ in range(6):
                for worker in workers.values():
                    assert worker.stdout.readline().strip() == "ready"
                for trial, labels in enumerate(list(permutations(workers)) * 4):
                    for order, name in enumerate(labels):
                        worker = workers[name]
                        print("go", file=worker.stdin, flush=True)
                        row = worker.stdout.readline().strip()
                        assert row
                        print(trial, order, name, row, sep=",", flush=True)
            for worker in workers.values():
                assert worker.wait(timeout=10) == 0
        finally:
            for worker in workers.values():
                if worker.poll() is None:
                    worker.terminate()


def measure(root, controls):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy("global.json", work)
        shutil.copy(PROBE / "Exchange.cs", work)
        shutil.copy(Path(__file__).with_name("EndpointProbe.cs"), work)
        project = (PROBE / "AllocationProbe.csproj").read_text().replace(
            '<ProjectReference Include="../../src/csharp/Http11/Http11.csproj" />',
            '<Reference Include="Http11"><HintPath>Http11.dll</HintPath></Reference>')
        (work / "Probe.csproj").write_text(project)
        shutil.copy(root / "before/csharp/Http11.dll", work)
        subprocess.run(["dotnet", "build", "-c", "Release", "-o", "app"],
                       cwd=work, check=True, stdout=sys.stderr)
        builds = ["before", "after"]
        for label in builds:
            shutil.copytree(work / "app", work / label)
            shutil.copy(root / label / "csharp/Http11.dll", work / label)
        if controls:
            return control(work)
        print("pair,build,zeros,selected,requests,cpu_ticks,bytes")
        for pair in range(12):
            for label in builds:
                data = subprocess.check_output(["dotnet", work / label / "Probe.dll"],
                                               text=True, env=dict(os.environ, DOTNET_TieredCompilation="0"))
                for row in data.splitlines():
                    print(pair, label, row, sep=",", flush=True)
            builds.reverse()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    measure(Path(sys.argv[1]).resolve(), sys.argv[2:] == ["--control"])
