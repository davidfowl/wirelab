"""Publish a separate recovery consumer for each measured native compiler input."""
from hashlib import sha256
import json
from pathlib import Path
import resource
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from ....first_fill.writer import inputs
from ..check import HERE, SOURCE, mutation, require, run


def publish(work, library):
    project = work / "Control"
    project.mkdir()
    shutil.copy(HERE / "Control/Control.csproj", project)
    # Add the existing Linux listener checks only to the disposable consumer.
    part = "tests/library/csharp/AcceptRetryChecks.cs"
    (project / "AcceptRetryChecks.cs").write_bytes(subprocess.check_output(["git", "show", f"{SOURCE}:{part}"]))
    code = (HERE / "Control/Program.cs").read_text()
    entry = "using var limit ="
    require(code.count(entry) == 1, "review control entry point")
    branch = 'if (args is ["accept-retry"]) { await AcceptRetryChecks.Check("all"); return; }\n'
    (project / "Program.cs").write_text(code.replace(entry, branch + entry))

    run("dotnet", "publish", project, "-c", "Release", "--disable-build-servers",
        "-r", "linux-x64", "--self-contained", "-p:PublishAot=true", "-p:InvariantGlobalization=true",
        "-p:CppCompilerAndLinker=g++", "-p:ServerGarbageCollection=true", f"-p:Library={library}",
        f"-p:PathMap={project}=/control", "-o", work / "out")
    rsp = project / "obj/Release/net11.0/linux-x64/native/Control.ilc.rsp"
    options = rsp.read_text(encoding="utf-8-sig").splitlines()
    refs = [x for x in options if x.endswith("Http11.dll")]
    require(len(refs) == 1 and refs[0].startswith("-r:") and
            (project / refs[0][3:]).read_bytes() == library.read_bytes() and
            "--runtimeopt:gcServer=1" in options and "-O" in options, "review consumer ILC inputs")
    return work / "out/Control"


def check(root):
    lines = ["-- Native consumer counters at drain. No timing or event order inferred."]
    manifest = {}
    for arm in ("stock", "scoped", "missing filter"):
        broken = arm == "missing filter"
        with TemporaryDirectory(dir=root) as folder:
            work = Path(folder)
            if broken:
                library = mutation(work)
            else:
                inputs.check(root / arm / "tree", root / arm)
                library = root / arm / "jit/Http11.dll"
            binary = publish(work, library)
            result = subprocess.run([binary], capture_output=True, text=True, timeout=20)
            if broken:
                require(result.returncode != 0 and "reports=0, injected=False, retries=1" in result.stderr,
                        "expected an unreported session fault and one spurious accept retry")
            else:
                if result.returncode:
                    raise ValueError(result.stderr)
                run(binary, "accept-retry")
            counts = tuple(map(int, result.stdout.split()))
            require(counts == ((0, 1, 1) if broken else (1, 0, 1)), f"{arm} counters {counts}")
            files = [library, binary] if broken else [library, binary, root / arm / "Store"]
            manifest[arm] = {p.name: sha256(p.read_bytes()).hexdigest() for p in files}
            lines.extend(("", f'-- Control sha256 {manifest[arm]["Control"]}', f'trace "{arm}"',
                          "  from scenario 1 seed 0", "  expect " + ("violates classified" if broken else "holds"),
                          f"  reported({counts[0]}) 0", f"  retried({counts[1]}) 0", f"  completed({counts[2]}) 0"))
    require(len({m["Http11.dll"] for m in manifest.values()}) == 3, "expected three distinct libraries")
    trace = root / "native.trace"
    trace.write_text("\n".join(lines) + "\n")
    run("vigil/bin/vigil", "judge", "vigil/models/accept_retry.vigil", trace, "--unit", "ms")
    (root / "native.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    check(Path(sys.argv[1]).resolve())
