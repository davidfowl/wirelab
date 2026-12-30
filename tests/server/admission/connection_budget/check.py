"""Judge shared-slot recordings from all three servers and optionally test an undercharged build."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
MODEL = ROOT / "spec/vigil/connection_budget.vigil"


def csharp_probe(project):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, check=True, timeout=120)
    output = project / "bin/Release/net11.0"
    result = subprocess.run(["dotnet", "Probe.dll"], cwd=output, capture_output=True,
                            text=True, timeout=30)
    return output, result


def judge(work, live, files, trace_path):
    if live.returncode:
        raise RuntimeError(live.stderr + live.stdout)
    trace = work / "live.trace"
    hashes = [f"-- {file.name} SHA-256 {hashlib.sha256(file.read_bytes()).hexdigest()}"
              for file in files]
    trace.write_text("\n".join(hashes) + "\n\n" + live.stdout)
    judged = subprocess.run([ROOT / "vigil/bin/vigil", "judge", MODEL, trace, "--unit", "ms"],
                            text=True, capture_output=True, timeout=30)
    if judged.returncode or not all(s in judged.stdout for s in ("a run of the scenario", "every property holds")):
        raise RuntimeError(judged.stderr + judged.stdout)
    print(judged.stdout.strip())
    if trace_path:
        shutil.copy(trace, trace_path)


def check_csharp(work, args):
    for name in ("global.json", "Directory.Build.props"):
        shutil.copy(ROOT / name, work)
    project = work / HERE.relative_to(ROOT)
    sources = work / "src/csharp"
    for target in (sources, project):
        shutil.copytree(ROOT / target.relative_to(work), target,
                        ignore=shutil.ignore_patterns("bin", "obj", "__pycache__"))

    output, live = csharp_probe(project)
    judge(work, live, [output / "Probe.dll", output / "Http11.dll"], args.trace)
    if args.controls:
        server = sources / "Server.cs"
        original = server.read_text()
        charge = "settings.ConnectionBudget?.Reserve(settings.MaxConnections)"
        if original.count(charge) != 2:
            raise ValueError("Expected immediate and graceful listener reservations")
        server.write_text(original.replace(charge, "settings.ConnectionBudget?.Reserve(1)"))
        _, broken = csharp_probe(project)
        if not broken.returncode or "InvalidDataException: first expected 3 free slots, got 4" not in broken.stderr:
            raise AssertionError("Expected a one-slot undercharge\n" + broken.stderr + broken.stdout)
        print("Caught a listener reserving one slot for a two-slot pool.")


def blood_probe(project):
    binary = project / "slots"
    subprocess.run(["blood", "build", "-o", binary], cwd=project, check=True, timeout=300)
    return subprocess.run([sys.executable, "-B", ROOT / "tools/netns.py", sys.executable,
                           "-B", project / "drive.py", binary],
                          text=True, capture_output=True, timeout=30)


def check_blood(work, args):
    project = (HERE / "blood").relative_to(ROOT)
    for path in (Path("src/blood"), project):
        shutil.copytree(ROOT / path, work / path, ignore=shutil.ignore_patterns(".blood", "bin", "wire", "slots"))
    (work / "workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{project}"] }}\n')
    probe = work / project
    judge(work, blood_probe(probe), [probe / "slots"], args.trace)
    if args.controls:
        server = work / "src/blood/shutdown.blood"
        original = server.read_text()
        charge = "reserve_connections(budget, options.connections.to_u64())"
        if original.count(charge) != 1:
            raise ValueError("Expected one graceful listener reservation")
        server.write_text(original.replace(charge, "reserve_connections(budget, 1)"))
        broken = blood_probe(probe)
        if not broken.returncode or "AssertionError: first expected 3 free slots, got 4" not in broken.stderr:
            raise AssertionError("Expected a one-slot undercharge\n" + broken.stderr + broken.stdout)
        print("Caught a Blood listener reserving one slot for a two-slot pool.")


def build_rattle(project, work):
    cache = Path(os.environ["XDG_CACHE_HOME"]) / "bazel"
    subprocess.run(["bazel", f"--output_user_root={cache}", f"--output_base={work / 'out'}",
                    "--batch", "build", "--lockfile_mode=error", "--remote_download_outputs=all",
                    ":connection_budget"], cwd=project, check=True)
    return project / "bazel-bin/connection_budget"


def rattle_probe(binary):
    verdict = binary.with_suffix(".verdict")
    if binary.samefile(verdict) or binary.read_bytes() != verdict.read_bytes():
        raise ValueError("Expected a separate matching Rattle verdict")
    return subprocess.run([sys.executable, "-B", ROOT / "tools/netns.py", binary],
                          text=True, capture_output=True, timeout=30)


def check_rattle(work, args):
    # Keep MODULE.bazel's relative toolchain path and mutate only the private copy.
    project = work / "repo/src/rattle"
    shutil.copytree(ROOT / "src/rattle", project, ignore=shutil.ignore_patterns("bazel-*"))
    tools = work / ".tools"
    tools.mkdir()
    (tools / "rattle").symlink_to((ROOT.parent / ".tools/rattle").resolve(strict=True))
    binary = build_rattle(project, work)
    judge(work, rattle_probe(binary), [binary, binary.with_suffix(".verdict")], args.trace)
    if args.controls:
        server = project / "src/lib.rs"
        original = server.read_text()
        charge = "self.reserve_connections(self.options.max_connections)"
        if original.count(charge) != 1:
            raise ValueError("Expected one listener pool reservation")
        server.write_text(original.replace(charge, "self.reserve_connections(1)"))
        broken = rattle_probe(build_rattle(project, work))
        if not broken.returncode or "first expected 3 free slots, got 4" not in broken.stderr:
            raise AssertionError("Expected a one-slot undercharge\n" + broken.stderr + broken.stdout)
        print("Caught a Rattle listener reserving one slot for a two-slot pool.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, help="save the judged recording and build hashes")
    parser.add_argument("--controls", action="store_true", help="also build and reject an altered server")
    parser.add_argument("--server", nargs="+", choices=("csharp", "blood", "rattle"), help="run only these servers")
    args = parser.parse_args()
    if args.trace and len(args.server or ()) != 1:
        parser.error("select one --server when saving a trace")
    for language, check in (("csharp", check_csharp), ("blood", check_blood), ("rattle", check_rattle)):
        if not args.server or language in args.server:
            with tempfile.TemporaryDirectory() as directory:
                check(Path(directory), args)
