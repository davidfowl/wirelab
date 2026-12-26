"""Check the gated and ungated pool equations and the premature-return trace."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[5] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(spec, expected=None):
    extra = "GrantsImplyOverlap" if spec == "Example" else ""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(HERE / "Waves.tla", work)
        (work / "Waves.cfg").write_text(f"""SPECIFICATION {spec}
INVARIANTS Accounting Overlap {extra}
PROPERTY Finish
""")
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={work}", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Waves"], cwd=work, timeout=60,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    marker = expected or "No error has been found"
    if marker not in output or bool(result.returncode) != bool(expected):
        raise ValueError(output[-3000:])
    if spec == "Example":
        def counts(key):
            return [int(i) for i in re.findall(r"^/\\ " + key + r" = (\d+)$", output, re.M)]
        trace = list(zip(*(counts(k) for k in ("taken", "returned", "idle", "hits")), strict=True))
        print("taken, returned, idle, hits", trace)
        if trace != [(0, 0, 0, 0), (1, 0, 0, 0), (2, 0, 0, 0), (2, 1, 1, 0),
                     (3, 1, 0, 1), (3, 2, 1, 1), (3, 3, 2, 1)]:
            raise ValueError(output[-3000:])
    if spec == "Base" and "Stuttering" not in output:
        raise ValueError(output[-3000:])
    print(spec, marker, next(s for s in reversed(output.splitlines()) if "distinct states found" in s), flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check("Spec")
    check("Example", "Invariant GrantsImplyOverlap is violated")
    check("Base", "Temporal properties were violated")
