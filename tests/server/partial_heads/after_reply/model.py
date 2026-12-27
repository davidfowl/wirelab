"""Does the existing Watch model require the worker to leave the shared poll set?"""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..after_large import PIN

JAR = Path(os.environ.get("TLC_JAR", "tla2tools.jar")).resolve()
EXPECTED = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def source(name):
    return subprocess.check_output(["git", "show", f"{PIN}:tla/{name}"], text=True)


def check(disabled):
    model = source("Watch.tla")
    header = "Leave(w) =="
    if model.count(header) != 1 or model.count("====" * 18) != 1:
        raise ValueError("unexpected Watch model")
    if disabled:
        model = model.replace(header, header + r" /\ FALSE")
    model = model[:model.rindex("\n====")] + r"""
AlwaysShared == \A c \in Conns : ~out[c]
=============================================================================
"""
    config = source("Watch.cfg") + "\nINVARIANT AlwaysShared\n"
    with TemporaryDirectory() as folder:
        Path(folder, "Watch.tla").write_text(model)
        Path(folder, "Watch.cfg").write_text(config)
        run = subprocess.run(["java", "-XX:ActiveProcessorCount=1", "-Xmx512m",
                              f"-Djava.io.tmpdir={folder}", "-cp", str(JAR), "tlc2.TLC",
                              "-workers", "1", "-fp", "0", "-seed", "1", "Watch"],
                             cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, timeout=600)
    if disabled:
        if run.returncode or "No error has been found" not in run.stdout:
            raise ValueError(run.stdout[-2000:])
    elif not run.returncode or "Invariant AlwaysShared is violated" not in run.stdout or "<Leave" not in run.stdout:
        raise ValueError(run.stdout[-2000:])
    print("Leave disabled" if disabled else "Leave witnessed",
          next(s for s in reversed(run.stdout.splitlines()) if "distinct states found" in s))


if __name__ == "__main__":
    if sha256(JAR.read_bytes()).hexdigest() != EXPECTED:
        raise ValueError("expected pinned TLC")
    check(False)
    check(True)
