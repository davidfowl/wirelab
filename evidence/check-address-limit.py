"""Check that the public listener tests detect a third admission (#112)."""
import argparse
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import sys
import tempfile

from rattle_probe import PROJECT, ROOT, build, prepare, replace

sys.path.insert(0, str(ROOT))
from tests.library.address_limit import AdmittedOverLimit, check

# A test that checks only for an error could pass on a failed build, a
# listener that refuses everyone, or a stalled server. Require the third 200.
CHANGES = {
    "csharp": ("src/csharp/AddressLimit.cs", "if (count >= limit) return false;", "if (count > limit) return false;"),
    "blood": ("src/blood/address.blood", "if count >= limit { return false }", "if count > limit { return false }"),
    "rattle": ("src/phase.rs", "if *count >= self.limit { return None; }", "if false { return None; }"),
}


def altered(work, name):
    if name == "rattle":
        plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
        graph = plan["query"](PROJECT)
        plan["audit"](graph, PROJECT)
        prepare(work, (PROJECT / "bazel-out").resolve().parent)
        shutil.copytree(PROJECT / "examples", work / "examples")
    else:
        for source in (Path("src") / name, Path("examples") / name):
            shutil.copytree(ROOT / source, work / source,
                            ignore=shutil.ignore_patterns("bin", "obj", ".blood", "wire", "hello"))
    file, old, new = CHANGES[name]
    path = work / file
    path.write_text(replace(path.read_text(), old, new))
    if name == "rattle":
        return [build(work, graph, entry="hello")]
    app = work / "examples" / name
    if name == "blood":
        (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
        subprocess.run(["blood", "build", "-o", "hello"], cwd=app, check=True, timeout=600)
        return [app / "hello"]
    shutil.copy(ROOT / "global.json", work)
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=600)
    return ["dotnet", app / "bin/Release/net11.0/Example.dll"]


def reject(name, command):
    try:
        check(name, command)
    except AdmittedOverLimit as error:
        print(name, "caught altered listener:", error, flush=True)
    else:
        raise AssertionError(f"{name}: altered listener passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("languages", nargs="*", help="default: csharp blood rattle")
    parser.add_argument("--rattle-replay", type=Path, help="existing altered native hello verdict")
    args = parser.parse_args()
    for name in args.languages or CHANGES:
        if name == "rattle" and args.rattle_replay:
            reject(name, [args.rattle_replay.resolve(strict=True)])
        else:
            with tempfile.TemporaryDirectory() as tmp:
                reject(name, altered(Path(tmp), name))
