"""Exercise both published JIT libraries and reject two focused controls."""
import argparse
from pathlib import Path
import resource
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .edit import edit, PIN

ROOT = Path(__file__).resolve().parents[4]
PROGRESS = Path("bench/deployment/footprint/accepts/Progress")
PARKED = Path("bench/deployment/heap/sustained/parked/Parked.cs.in")
PASS = "16 concurrent handlers, reuse, refill, queued handover and spare-slot stop passed"


def build(project, output):
    subprocess.run(["dotnet", "build", project, "-c", "Release", "--disable-build-servers",
                    "-o", output, "-v:q"], cwd=project, check=True)


def consumer(tree, name):
    project = tree / name
    project.mkdir()
    # Use the exact library from build.sh, never a project rebuild for the passing runs.
    template = (tree / PROGRESS / "Progress.csproj").read_text()
    reference = '<ProjectReference Include="$(Library)" />'
    if template.count(reference) != 1:
        raise ValueError("review the Progress project")
    (project / f"{name}.csproj").write_text(template.replace(
        reference, '<Reference Include="Http11" HintPath="../Http11.dll" />'))
    if name == "Parked":
        shutil.copy(tree / PARKED, project / "Program.cs")
        for source in ("ManualClock.cs", "ScriptedStream.cs"):
            shutil.copy(tree / "tests/library/csharp" / source, project)
    else:
        shutil.copy(tree / PROGRESS / "Program.cs", project)
    build(project, project / "bin")
    return project / "bin" / f"{name}.dll"


def run(app, library, *, omit=False, limited=False):
    shutil.copyfile(library, app.with_name("Http11.dll"))
    args = ["--slots", "4"] if limited else []
    result = subprocess.run(["dotnet", app, *args], text=True, cwd=app.parent, timeout=30,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if limited:
        if result.returncode and "System.TimeoutException: first held 4/16 handlers" in result.stdout:
            return
    else:
        expected = ["blank EOF status=400 calls=0 Rejected=1"] if omit else (
            [PASS] if app.stem == "Progress" else [])
        if result.returncode == int(omit) and result.stdout.splitlines() == expected:
            return
    raise ValueError(f"{library} {app.stem} {args} exited {result.returncode}: {result.stdout}")


def check(work, tree):
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", PROGRESS, PARKED, "tests/library/csharp"], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    stock, inline = (work / arm / "jit/Http11.dll" for arm in ("stock", "inline"))
    if stock.read_bytes() == inline.read_bytes():
        raise ValueError("expected distinct JIT builds")
    shutil.copy(stock, tree)
    parked, progress = consumer(tree, "Parked"), consumer(tree, "Progress")
    server = tree / "src/csharp/Server.cs"
    original = server.read_text()
    for arm, library in (("stock", stock), ("inline", inline)):
        run(parked, library)
        run(progress, library)
        run(progress, library, limited=True)
        server.write_text(original)
        if arm == "inline":
            edit(tree)
        source = server.read_text()
        retry = "await Fill();\n                    line = await RequestLine(true);"
        if source.count(retry) != 1:
            raise ValueError("review refill after blank line")
        server.write_text(source.replace(retry, "line = await RequestLine(true);"))
        build(tree / "src/csharp/Http11", tree / "omit")
        run(parked, tree / "omit/Http11.dll", omit=True)
        print(arm, "13 schedules and 49 requests passed, missing refill and four slots detected", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # Expected unhandled timeout in Progress.
    with TemporaryDirectory(dir="/dev/shm") as folder:
        check(args.work.resolve(), Path(folder))
