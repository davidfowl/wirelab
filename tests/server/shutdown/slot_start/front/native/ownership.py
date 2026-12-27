"""Replay failed launches, stops and the omitted-join fault in both deployment modes."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from ...run import ROOT, build


def check(arm):
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        # Join uses Live plus a hold point on rollback. Without a hold,
        # the observer returns a completed task. Use the same binary twice.
        shutil.copy(ROOT / "Directory.Build.props", tree)
        project = tree / "probe"
        dll = build(project, "Join", arm)
        out = tree / "native"
        subprocess.run(["dotnet", "publish", project / "Live/Live.csproj", "-c", "Release",
                        "--disable-build-servers", "-r", "linux-x64", "--self-contained",
                        "-p:PublishAot=true", "-p:CppCompilerAndLinker=g++", "-o", out],
                       cwd=project, check=True, timeout=420)
        cases = [(["Join"], 18)] if arm == "async-skip" else [([], 44), (["Join"], 18)]
        for args, count in cases:
            traces = []
            for command in (["dotnet", dll], [out / "Live"]):
                lines = subprocess.check_output([*command, arm, *args], text=True, timeout=180)
                summary = [line for line in lines.splitlines() if line.startswith("graceful=")]
                if len(set(summary)) != count or len(summary) != count:
                    raise ValueError("incomplete or repeated schedule")
                early = "True" if arm == "async-skip" else "False"
                if any(f" early={early} " not in line for line in summary):
                    raise ValueError("unexpected return while a slot was held")
                traces.append(lines)
            if traces[0] != traces[1]:
                raise ValueError("native and JIT traces differ")
            print(arm, args, count, "matching schedules", flush=True)


if __name__ == "__main__":
    check("async")
    check("async-skip")
