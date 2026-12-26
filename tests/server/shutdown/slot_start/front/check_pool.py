"""Run the #234 pooled worker controls separately from all timed runs."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..run import PROJECT, ROOT, instrument
from .check import fanout, launch, listeners
from .pool import HERE


def drain(work):
    shutil.copy(ROOT / "global.json", work)
    controls = {
        "normal": (0, "810 single-consumer schedules passed", ""),
        "early": (2, "", "returned with pending worker"),
        "stale": (3, "", "touched unowned worker"),
        "suffix": (3, "", "touched unowned worker"),
    }
    for name, expected in controls.items():
        project = work / name
        project.mkdir()
        (project / "Drain.csproj").write_text(PROJECT.format(output="Exe", reference=""))
        shutil.copy(HERE / "Drain.cs.in", project / "Program.cs")
        join = project / "PoolJoin.cs"
        shutil.copy(HERE / "PoolJoin.cs.in", join)
        if name == "early":
            instrument(join, [("failure = ex;", "failure = ex;\n                if (i + 1 < count) return;")])
        elif name == "stale":
            instrument(join, [("await workers[i];", "await workers[i]; _ = workers[i].IsCompleted;")])
        elif name == "suffix":
            instrument(join, [("if (!rollback", "if (count < workers.Length) _ = workers[count].IsCompleted;\n        if (!rollback")])
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                       cwd=project, check=True, timeout=180)
        result = subprocess.run(["dotnet", "bin/Release/net11.0/Drain.dll"], cwd=project,
                                capture_output=True, text=True, timeout=60)
        actual = result.returncode, result.stdout.strip(), result.stderr.strip()
        if actual != expected:
            raise ValueError(actual)
        print(f"Caught {name}" if name != "normal" else actual[1], flush=True)


if __name__ == "__main__":
    subprocess.run(["lean", HERE / "model/PoolJoin.lean"], check=True, timeout=180)
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=2) as pool:
        work = Path(tmp)
        jobs = []
        for name, run, args in (("drain", drain, ()), ("lifecycle", listeners, ("pool",)),
                                ("fanout", fanout, (("pool",),)), ("launch", launch, ("pool",))):
            (work / name).mkdir()
            jobs.append(pool.submit(run, work / name, *args))
        for job in jobs:
            job.result()
