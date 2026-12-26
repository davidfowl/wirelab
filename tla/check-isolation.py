"""Show that recovery alone admits serial listeners and locks held across idle reads."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[1] / "scratch/tla2tools.jar")).resolve()


def check(fault, *, model="Isolation", omit=None, expected="No error has been found"):
    with TemporaryDirectory() as directory:
        work = Path(directory)
        shutil.copy(HERE / f"{model}.tla", work)
        cfg = (HERE / f"{model}.cfg").read_text().replace('"none"', f'"{fault}"')
        if omit:
            if cfg.count(" " + omit) != 1:
                raise ValueError(omit)
            cfg = cfg.replace(" " + omit, "")
        (work / f"{model}.cfg").write_text(cfg)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={work}", "-Xmx192m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", model],
            cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        if expected not in result.stdout or (result.returncode == 0) != (expected == "No error has been found"):
            raise RuntimeError(result.stdout)
        states = next(line for line in result.stdout.splitlines() if "distinct states found" in line)
        print(model, fault, "omit " + omit if omit else "full spec", expected, states)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
        raise RuntimeError("Unexpected TLC jar")
    check("none")
    # TLC does not name a violated temporal property. Each change must pass
    # once that property is omitted, which leaves it as the only cause.
    for fault in ("serial", "lock"):
        check(fault, omit="Independent")
        check(fault, expected="Temporal properties were violated")
    check("overbook", expected="Invariant Bound is violated")

    check("none", model="WaitingRoom")
    check("waitForFin", model="WaitingRoom", omit="Recovery")
    check("waitForFin", model="WaitingRoom", expected="Temporal properties were violated")
    check("overbook", model="WaitingRoom", expected="Invariant Bound is violated")
