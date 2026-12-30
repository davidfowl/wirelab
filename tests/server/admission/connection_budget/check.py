"""Judge a fresh C# shared-slot recording and optionally test an undercharged build."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
MODEL = ROOT / "spec/vigil/connection_budget.vigil"


def probe(project):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, check=True, timeout=120)
    output = project / "bin/Release/net11.0"
    result = subprocess.run(["dotnet", "Probe.dll"], cwd=output, capture_output=True,
                            text=True, timeout=30)
    return output, result


def check(work, args):
    for name in ("global.json", "Directory.Build.props"):
        shutil.copy(ROOT / name, work)
    project = work / HERE.relative_to(ROOT)
    sources = work / "src/csharp"
    for target in (sources, project):
        shutil.copytree(ROOT / target.relative_to(work), target,
                        ignore=shutil.ignore_patterns("bin", "obj", "__pycache__"))

    output, live = probe(project)
    if live.returncode:
        raise RuntimeError(live.stderr + live.stdout)
    trace = work / "live.trace"
    hashes = [f"-- {dll} SHA-256 {hashlib.sha256((output / dll).read_bytes()).hexdigest()}"
              for dll in ("Probe.dll", "Http11.dll")]
    trace.write_text("\n".join(hashes) + "\n\n" + live.stdout)
    judged = subprocess.run([ROOT / "vigil/bin/vigil", "judge", MODEL, trace, "--unit", "ms"],
                            text=True, capture_output=True, timeout=30)
    if judged.returncode or not all(s in judged.stdout for s in ("a run of the scenario", "every property holds")):
        raise RuntimeError(judged.stderr + judged.stdout)
    print(judged.stdout.strip())
    if args.trace:
        shutil.copy(trace, args.trace)

    if args.controls:
        server = sources / "Server.cs"
        original = server.read_text()
        charge = "settings.ConnectionBudget?.Reserve(settings.MaxConnections)"
        if original.count(charge) != 2:
            raise ValueError("Expected immediate and graceful listener reservations")
        server.write_text(original.replace(charge, "settings.ConnectionBudget?.Reserve(1)"))
        _, broken = probe(project)
        if not broken.returncode or "InvalidDataException: first expected 3 free slots, got 4" not in broken.stderr:
            raise AssertionError("Expected a one-slot undercharge\n" + broken.stderr + broken.stdout)
        print("Caught a listener reserving one slot for a two-slot pool.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, help="save the judged recording and build hashes")
    parser.add_argument("--controls", action="store_true", help="also build and reject an altered server")
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory), parser.parse_args())
