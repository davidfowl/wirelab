"""The POST with Expect must progress through two separately flushed heads."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
JAR = Path(sys.argv[1]).resolve()
if hashlib.sha256(JAR.read_bytes()).hexdigest() != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
    raise ValueError("Use the TLC build pinned in scripts/setup-toolchains.sh")


def check(fault, expected=None, *, drop_publication=False):
    config = (ROOT / "tla/UploadUpgrade.cfg").read_text().replace('"none"', f'"{fault}"')
    if drop_publication:
        config = config.replace(" Publication", "")
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        (work / "UploadUpgrade.tla").write_bytes((ROOT / "tla/UploadUpgrade.tla").read_bytes())
        (work / "UploadUpgrade.cfg").write_text(config)
        run = subprocess.run(["java", f"-Djava.io.tmpdir={work}", "-Xmx128m", "-cp", JAR, "tlc2.TLC", "-workers", "1",
                              "-seed", "1", "UploadUpgrade"], cwd=work, timeout=90, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if (run.returncode == 0) != (expected is None) or (expected or "No error has been found") not in run.stdout:
        raise RuntimeError(run.stdout)
    if expected:
        last = dict(re.findall(r"(\w+) = (.+)", run.stdout.split("State ")[-1]))
        witness = {
            "grant": last["sent"] == "0" and last["written"] == "1" and last["flushed"] == "0",
            "boundary": last["written"] == "2" and int(last["consumed"]) + 1 == int(last["last"]),
            "owner": last["owner"] == "TRUE" and last["flushed"] == "1",
        }
        if not witness[fault]:
            raise RuntimeError("Unexpected trace\\n" + run.stdout)
    count = next(line for line in reversed(run.stdout.splitlines()) if "distinct states found" in line)
    print(fault, "without Publication" if drop_publication else "full", expected or "passed", count, flush=True)


check("none")
check("grant", "Deadlock reached")
check("boundary", "Invariant Boundary is violated")
check("owner", "Invariant Publication is violated")
check("owner", drop_publication=True)
