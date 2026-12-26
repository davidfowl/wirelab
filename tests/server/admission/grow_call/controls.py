"""Compile #177 caller controls privately and check each actual assembly."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[4]
CALL = "CanMaterialize(count, fixedLength)"
# Keep the helper itself unchanged. Only count+1 has a separate allocation check.
CASES = (
    ("stock", "stock", None),
    ("received", "plus", (CALL, "CanMaterialize(count + 1, fixedLength)")),
    # Same opcode sequence, different field token. The tail length and
    # total count diverge after filling the second block.
    ("field", "skip", (CALL, "CanMaterialize(used, fixedLength)")),
    ("declared", "skip", (CALL, "CanMaterialize(count, fixedLength + 1)")),
    ("branch", "skip", (CALL, "!" + CALL)),
    ("cap", "stock", ("Grow(fixedLength);", "Grow(Math.Min(fixedLength, MaxBlockBytes));")),
    ("capacity", "skip", ("Materialize(fixedLength);", "Materialize(fixedLength + 1);")),
)


def build(work, change):
    source = ROOT / "src/csharp"
    target = work / "src/csharp"
    project = target / "Http11"
    shutil.copy(ROOT / "global.json", work)
    shutil.copytree(source / "Http11", project, ignore=shutil.ignore_patterns("bin", "obj"))
    for path in source.glob("*.cs"):
        shutil.copy(path, target)
    if change:
        path = target / "BodyBuffer.cs"
        text = path.read_text()
        start = text.index("    public void Append(")
        end = text.index("    void Materialize(int capacity)", start)
        grow = text[start:end]
        old, new = change
        if grow.count(old) != 1:
            raise ValueError(f"expected one occurrence of {old} in Grow")
        path.write_text(text[:start] + grow.replace(old, new) + text[end:])

    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    f"-p:PathMap={work}=/src", "-v:q"], cwd=project, check=True, timeout=180)
    return (project / "bin/Release/net11.0/Http11.dll").resolve(strict=True)


def check(name, boundary, assembly):
    result = subprocess.run([sys.executable, "evidence/check-body-storage.py",
                             "--assembly", assembly, "--boundary", boundary],
                            cwd=ROOT, capture_output=True, text=True, timeout=300)
    output = result.stdout + result.stderr
    if "BodyStorageIL.refines" not in result.stdout or "sorryAx" in output:
        raise AssertionError(f"{name}: helper proof missing or incomplete\n{output}")
    if name == "cap":
        if result.returncode <= 0 or "Unexpected ownership at 65537 of 131073 bytes" not in output:
            raise AssertionError(f"expected capped declaration to fail at the split\n{output}")
        print("Capped declaration rejected at 65537 of 131073 bytes", flush=True)
        return
    if boundary != "skip" and "Boundary passed" not in output:
        raise AssertionError(f"{name}: expected the boundary control to pass\n{output}")
    if name == "stock":
        if result.returncode or "Grow rejected" in output or "Grow.refines" not in result.stdout:
            raise AssertionError(f"stock failed\n{output}")
    elif result.returncode <= 0 or "Grow rejected" not in output:
        raise AssertionError(f"{name}: expected rejection of the compiled caller\n{output}")
    print(result.stdout.rstrip())
    print(name, "caller accepted" if name == "stock" else "Grow rejected", flush=True)


def main():
    for name, boundary, change in CASES:
        with tempfile.TemporaryDirectory() as directory:
            assembly = build(Path(directory), change)
            check(name, boundary, assembly)


if __name__ == "__main__":
    main()
