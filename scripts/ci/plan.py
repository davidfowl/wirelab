"""Select cheap checks since the last successful push, including cancelled work."""
import os
import subprocess

SERVERS = {"csharp", "blood", "rattle"}
MODELS = {"lean", "tlc"}
SPECS = {"vigil"}
ALL = SERVERS | MODELS | SPECS
ADMISSION = {
    "src/csharp/RequestBodyBudget.cs", "src/csharp/Server.cs",
    "src/csharp/ServerApplication.cs", "src/csharp/ServerOptions.cs",
    "src/blood/application.blood", "src/blood/listener.blood", "src/blood/shutdown.blood",
    "src/rattle/src/lib.rs", "conformance/check.py", "scripts/ci/admission.py",
}


def select(paths):
    selected = set()
    for path in paths:
        if path.endswith(".md"):
            continue
        if path in ADMISSION:
            selected.update(MODELS)
        elif path.startswith("scripts/ci/") or path in (".github/workflows/fast-checks.yml", "env.sh"):
            return ALL
        elif path in ("conformance/run.py", "conformance/cases.json", "tests/library/consumers.py",
                      "tests/interop.py") or path.startswith("tests/framing/"):
            selected.update(SERVERS)
        elif path == "workspace.blood":
            selected.update({"blood", "vigil"})
        elif path.startswith(("vigil/", "spec/vigil/")):
            selected.add("vigil")
        elif path in ("global.json", "scripts/setup-dotnet.sh"):
            selected.add("csharp")
        elif path in ("lean/StreamLength.lean", "lean/BodyBudget.lean"):
            selected.add("lean")
        elif path in ("tla/Admission.cfg", "tla/Admission.tla"):
            selected.add("tlc")
        for name in SERVERS:
            if path.startswith((f"src/{name}/", f"examples/{name}/", f"tests/library/{name}/")):
                selected.add(name)
    return selected


def plan(base):
    if not base or subprocess.run(["git", "merge-base", "--is-ancestor", base, "HEAD"]).returncode:
        return ALL
    changed = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z", base, "HEAD"])
    return select(os.fsdecode(changed).split("\0"))


if __name__ == "__main__":
    # Manual dispatch and an unavailable baseline both exercise all six steps.
    selected = plan(os.environ.get("LAST_GREEN"))
    for name in sorted(ALL):
        print(f"{name}={str(name in selected).lower()}")
