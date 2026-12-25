"""Connect the sampled guard to the model and show what that proof misses."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
deadline = runpy.run_path(str(ROOT / "evidence/check-request-deadline.py"))
CHECKS = deadline["CHECKS"]

# This theorem binds the abstract guard to the two instruction sequences
# extracted from this build. It says nothing about instructions after the guard.
BRIDGE = """import ReadCompletion
import ReadPublication

open ReadPublication
def cilGuard : Guard := fun prior last body handler cancelled =>
  ReadCompletion.permits cancelled CompletionBytes.pull = some true ∧
  ReadCompletion.timely (prior.sum + last : Nat) (min body handler : Nat)
    CompletionBytes.comparison = some true

theorem cilExact : GuardSpec cilGuard := ReadCompletion.completion

theorem cilPublication (s : Sample) (before : List UInt8) (part : Slice) (xs : List Event)
    (ok : cilGuard s.prior s.last s.body s.handler s.cancelled) :
    read s before part xs =
      ⟨before ++ payload xs, some (payload xs).length, part == .fixedFinal, signalled xs⟩ :=
  published cilExact s before part xs ok

#print axioms cilPublication
"""


def check(work, build, changed):
    subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "-v:q",
                    "--disable-build-servers"], cwd=build, check=True, timeout=180)
    deadline["extract_guards"](work, (build / CHECKS).with_name("Http11.dll"))
    for name in ("RequestEnd", "ReadCompletion", "ReadPublication", "Bridge"):
        result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                                env=dict(os.environ, LEAN_PATH=str(work)), timeout=90,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if result.returncode or "sorryAx" in result.stdout or (
                name == "Bridge" and "'cilPublication'" not in result.stdout):
            raise RuntimeError(result.stdout)
    print("Lean accepted the extracted guard and conditional publication theorem.")
    # The previous schedules do not cancel between the grant and count.
    for case in ("request-deadline", "read-publication"):
        result = subprocess.run(["dotnet", CHECKS, case], cwd=build, text=True,
                                capture_output=True, timeout=60)
        if changed and case == "read-publication":
            expected = [f"{cut} {mode} Destination: Wrong publication"
                        for cut in ("Fixed", "Chunk") for mode in ("inline", "split")]
            if result.returncode != 1 or result.stderr.splitlines() != expected:
                raise RuntimeError(result.stdout + result.stderr)
            print("All four destination schedules rejected a revoked count after the copy.")
        else:
            if result.returncode or (case == "read-publication" and
                                     result.stdout.strip() != "25 read publication schedules passed."):
                raise RuntimeError(result.stdout + result.stderr)
            print(result.stdout.strip())


def main(work):
    for name in ("RequestEnd", "ReadCompletion", "ReadPublication"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), work)
    (work / "Bridge.lean").write_text(BRIDGE)
    check(work, ROOT, False)
    shutil.copy(ROOT / "global.json", work)
    for path in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / path, work / path, ignore=shutil.ignore_patterns("obj", "bin"))
    source = work / "src/csharp/Server.cs"
    code = source.read_text()
    copy = "input.AsSpan(pos, count).CopyTo(destination.Span);"
    if code.count(copy) != 1:
        raise ValueError("Expected a single pull copy")
    source.write_text(code.replace(copy, copy + "\n                token.ThrowIfCancellationRequested();"))
    check(work, work, True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        main(Path(folder))
