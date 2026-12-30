"""Check hosted request cancellation across applications against the shared model."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def run(project):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, check=True, timeout=120)
    output = project / "bin/Release/net11.0"
    result = subprocess.run(["dotnet", "Probe.dll"], cwd=output, capture_output=True,
                            text=True, timeout=30)
    return output, result


def check(work, args):
    for path in ("global.json", "Directory.Build.props", "tests/library/csharp/TestConnection.cs"):
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / path, work / path)
    for source in (HERE, ROOT / "src/csharp"):
        shutil.copytree(source, work / source.relative_to(ROOT),
                        ignore=shutil.ignore_patterns("bin", "obj", "__pycache__"))

    project = work / HERE.relative_to(ROOT)
    output, result = run(project)
    if result.returncode:
        raise RuntimeError(result.stderr + result.stdout)
    trace = work / "request.trace"
    hashes = [f"-- {name} SHA-256 {hashlib.sha256((output / name).read_bytes()).hexdigest()}"
              for name in ("Probe.dll", "Http11.dll")]
    trace.write_text("\n".join(hashes) + "\n\n" + result.stdout)
    judged = subprocess.run([ROOT / "vigil/bin/vigil", "judge", ROOT / "spec/vigil/request_budget.vigil",
                             trace, "--unit", "ms"], text=True, capture_output=True, timeout=30)
    if judged.returncode or not all(s in judged.stdout for s in ("a run of the scenario", "every property holds")):
        raise RuntimeError(judged.stderr + judged.stdout)
    print(judged.stdout.strip())
    if args.trace:
        shutil.copy(trace, args.trace)

    if args.controls:
        source = work / "src/csharp/ServerApplication.cs"
        original = source.read_text()
        deferred = "else _ = ReturnAfterAsync(pending, this);"
        if original.count(deferred) != 1:
            raise ValueError("Expected a single deferred refund")
        source.write_text(original.replace(deferred, "else Return();"))
        _, broken = run(project)
        if not broken.returncode or "cancelled expected 0 free requests, got 1" not in broken.stderr:
            raise AssertionError("Expected a premature refund\n" + broken.stderr + broken.stdout)
        print("Caught a request slot returned before its handler settled.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, help="save the judged trace with build hashes")
    parser.add_argument("--controls", action="store_true", help="check the early refund control")
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory), parser.parse_args())
