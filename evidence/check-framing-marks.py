"""Give tests/framing/marks a server that takes each body to be one byte short.

This is the mutant one_byte_short of vigil/models/framing.vigil, in the real
C#, Blood, Rattle and C17 servers. `vigil judge` must refuse the marks of every cut.
Rattle is built with rustc here, so its altered build carries no native verdict.
Build vigil/bin/vigil first."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.framing.marks import run

MARKS = "tests/framing/marks"
RUSTC = "rustc --edition=2024 -A warnings -O"
# Library, file, original text, altered text, where to build, how, and the program.
FAULTS = {
    "csharp": ("src/csharp", "Server.cs", "                var coding = chain.Finish();\n",
               "                var coding = chain.Finish();\n                if (length > 0) length--;\n",
               f"{MARKS}/csharp", "dotnet build -c Release --disable-build-servers --verbosity quiet", None),
    "blood": ("src/blood", "server.blood", "            req.chunked = mode == .Chunks\n",
              "            req.chunked = mode == .Chunks\n            if req.length > 0 { req.length -= 1 }\n",
              f"{MARKS}/blood", "blood build -o marks", None),
    "rattle": ("src/rattle", "src/message.rs", "        size: size.unwrap_or(0),\n",
               "        size: size.unwrap_or(0).saturating_sub(1),\n", "src/rattle",
               f"{RUSTC} --crate-type rlib --crate-name http11 src/lib.rs -o libhttp11.rlib && "
               f"{RUSTC} --extern http11=libhttp11.rlib checks/framing_marks.rs -o marks", "src/rattle/marks"),
    "c17": ("src/c", "core/framing.c", "        if (plan->length > WL_BODY_LIMIT) return 413;\n",
            "        if (plan->length > WL_BODY_LIMIT) return 413;\n        if (plan->length) plan->length--;\n",
            f"{MARKS}/c17", "sh build.sh", None),
}


def altered(name, folder):
    library, file, old, new, where, build, program = FAULTS[name]
    skip = shutil.ignore_patterns("bin", "obj", "marks", "bazel-*", ".blood", "*.a")
    shutil.copytree(ROOT / library, folder / library, ignore=skip)
    shutil.copytree(ROOT / MARKS, folder / MARKS, ignore=shutil.ignore_patterns("bin", "obj", "__pycache__", ".blood", "*.a"))
    shutil.copy(ROOT / "global.json", folder)
    (folder / "workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{MARKS}/blood"] }}\n')
    text = (folder / library / file).read_text()
    if text.count(old) != 1:
        raise RuntimeError(f"cannot alter {file}")
    (folder / library / file).write_text(text.replace(old, new))
    result = subprocess.run(build, shell=True, cwd=folder / where, text=True, capture_output=True, timeout=300)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    return [str(folder / program)] if program else [part.replace(str(ROOT), str(folder)) for part in run.SERVERS[name]]


def refused(name, folder):
    """How many cuts the scenario refuses, and why."""
    folder.mkdir()
    trace = folder / "altered.trace"
    trace.write_text("\n".join(run.record(name, altered(name, folder))) + "\n")
    out = subprocess.run([ROOT / "vigil/bin/vigil", "judge", ROOT / "vigil/models/framing.vigil", trace, "--unit", "ns"],
                         text=True, capture_output=True, timeout=60).stdout.splitlines()
    cuts = [line for line in out if ", cut " in line]
    bad = [line for line in cuts if not line.startswith("ok") and "both_answered" in line and "nothing_left_in_the_buffer" in line]
    if len(cuts) != len(run.STREAM) - 1 or len(bad) != len(cuts):
        raise RuntimeError(f"{name}: refused {len(bad)} of {len(cuts)}\n" + "\n".join(out[:20]))
    return f"caught: {name}, a body one byte short, at all {len(bad)} cuts"


with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
    for line in pool.map(lambda name: refused(name, Path(tmp) / name), FAULTS):
        print(line, flush=True)
