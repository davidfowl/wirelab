"""Require the spare-capacity witness when the global check is removed."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .trial import require

PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(mode, name="Spare", witness=()):
    jar = Path(os.environ["TLC_JAR"]).resolve()
    require(sha256(jar.read_bytes()).hexdigest() == PIN, "TLC pin")
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name(name+".tla"), tmp)
        Path(tmp, name+".cfg").write_text(f'INIT Init\nNEXT Next\nCONSTANT Mode = "{mode}"\nINVARIANT Goal\n')
        proc = subprocess.run(["java", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1", "-Xmx96m",
                               f"-Djava.io.tmpdir={tmp}", "-cp", jar, "tlc2.TLC", "-workers", "1",
                               "-fp", "0", "-seed", "1", name], cwd=tmp, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    log = proc.stdout
    if witness:
        require(proc.returncode != 0 and "Invariant Goal is violated" in log and all(
            s in log.rsplit("State ", 1)[-1] for s in witness), log[-800:])
    else:
        require(proc.returncode == 0 and "No error has been found" in log, log[-800:])
    print(name, mode, next(line for line in log.splitlines() if "distinct states found" in line))


if __name__ == "__main__":
    check("shared")
    check("local", witness=("live = 0", "displaced = TRUE"))
    check("shared", "Route")
    check("local", "Route", ("retired = 2",))
    check("copy", "Route", ("held = {1, 2}",))
    check("shared", "Retire")
    check("forget", "Retire", ("closes = 2", "finishing = TRUE"))
    check("stale", "Retire", ('sample = "vacant"', "closes = 1"))
    check("skip", "Retire", ('sample = "readable"', 'choice = "C"'))
    check("shared", "Reserve")
    for mode in ("omit", "atomic"):
        check(mode, "Reserve", ('route = "held"', 'accept = "allowed"'))
    check("shared", "Refill")
    check("early", "Refill", ("starts = 1", "mature = {}"))
    check("copy", "Refill", ("starts = 1", "waiting = {1}", "draining = {1}"))
    check("overflow", "Refill", ("starts = 3", "draining = {1, 2, 3}"))
    check("shared", "Turn")
    check("overlap", "Turn", ("queued = 2",))
    check("jump", "Turn", ("skipped = TRUE",))
    check("stale", "Turn", ("closed = TRUE", "claim = TRUE"))
    check("shared", "Leave")
    check("split", "Leave", ("leaving = TRUE", "extra = TRUE"))
    check("expiry", "Leave", ("leaving = FALSE", "extra = TRUE"))
