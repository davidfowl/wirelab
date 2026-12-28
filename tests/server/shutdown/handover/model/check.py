"""Check preparation and drain on a listener shared by two generations."""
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


def check(rule, scenario="none", actions=()):
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Handover.tla", tmp)
        Path(tmp, "Handover.cfg").write_text(
            f'SPECIFICATION Spec\nCONSTANT Scenario = "{scenario}"\n{rule}\n')
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Handover"],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=tmp, timeout=60)
    output = result.stdout
    trace = re.findall(r"^State \d+: <(\w+)", output, re.M)
    if actions:
        reason = {
            "INVARIANT NoOverlap": "Invariant NoOverlap is violated",
            "PROPERTY Grace": "Action property Grace is violated",
            "PROPERTY Admission": "Action property Admission is violated",
            "PROPERTY NoRenewal": "Action property NoRenewal is violated",
            "PROPERTY DrainStart": "Action property DrainStart is violated",
            "PROPERTY Expiry": "Action property Expiry is violated",
        }.get(rule, "Temporal properties were violated")
        ok = result.returncode != 0 and reason in output and all(a in trace for a in actions)
    else:
        ok = result.returncode == 0 and "No error has been found" in output
    if not ok:
        raise RuntimeError(output[-4000:])
    count = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    print(rule, scenario, " -> ".join(trace) or count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    for signals in ("none", "timerOnly"):
        check("PROPERTY Progress Queue NoRenewal Admission Grace DrainStart Expiry", signals)
    check("INVARIANT NoOverlap", actions=("Prepare", "Send", "Admit", "Finish", "TakeB", "ReplyB"))
    check("PROPERTY SendGuaranteesReply", actions=("Prepare", "Send", "Retire"))
    check("PROPERTY Admission", "late", ("Admit",))
    check("PROPERTY Queue", "steal", ("Prepare", "TakeA"))
    check("PROPERTY Grace", "abort", ("Admit", "Finish"))
    check("PROPERTY DrainStart", "earlyPrepare", ("Prepare", "Deliver"))
    check("PROPERTY Expiry", "earlyGrace", ("Stop", "Deliver"))
    for phase in ("preparing", "draining"):
        check("PROPERTY NoRenewal", phase, ("Tick", "Repeat"))
