"""Show that recovery alone admits serial listeners and locks held across idle reads."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[1] / "scratch/tla2tools.jar")).resolve()


def check(fault, *, recovery_only=False, expected="No error has been found"):
    with TemporaryDirectory() as directory:
        work = Path(directory)
        shutil.copy(HERE / "Isolation.tla", work)
        cfg = (HERE / "Isolation.cfg").read_text().replace('"none"', f'"{fault}"')
        if recovery_only:
            cfg = cfg.replace(" Independent", "")
        (work / "Isolation.cfg").write_text(cfg)
        result = subprocess.run(
            ["java", "-Xmx192m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "Isolation"],
            cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        if expected not in result.stdout or (result.returncode == 0) != (expected == "No error has been found"):
            raise RuntimeError(result.stdout)
        print(fault, "recovery only" if recovery_only else "full spec", expected)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != "b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7":
        raise RuntimeError("Unexpected TLC jar")
    check("none")
    for fault in ("serial", "lock"):
        check(fault, recovery_only=True)
        check(fault, expected="Temporal property Independent was violated")
    check("overbook", expected="Invariant Bound is violated")
