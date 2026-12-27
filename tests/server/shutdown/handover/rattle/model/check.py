"""Replay the two gates of Rattle's inherited listener and check each control."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[6] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
RULES = ("INVARIANTS NewGate Exclusive Capacity LastRetired NoEarlyDrop\n"
         "PROPERTIES AcceptGate HeadGate NoRenewal Progress Queue")


def check(rule=RULES, fault="none", witness=""):
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Handoff.tla", tmp)
        Path(tmp, "Handoff.cfg").write_text(
            f'SPECIFICATION Spec\nCONSTANT Fault = "{fault}"\n{rule}\n')
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Handoff"],
            cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    output = run.stdout
    if witness:
        actions = re.findall(r"^State \d+: <(\w+)", output, re.M)
        kind, name = rule.split()
        label = "Invariant" if kind == "INVARIANT" else "Action property"
        trace = iter(actions)
        ok = (run.returncode != 0 and f"{label} {name} is violated" in output
              and all(step in trace for step in witness.split()))
        report = " -> ".join(actions)
    else:
        ok = run.returncode == 0 and "No error has been found" in output
        report = next((s for s in reversed(output.splitlines()) if "distinct states found" in s), "")
    if not ok:
        raise RuntimeError(output[-3500:])
    print(fault, rule, report, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    check(fault="timerOnly")
    check("PROPERTY NoOverlap", witness="Prepare Return TakeNew Admit")
    check("INVARIANT NoRace", witness="TakeOld Prepare Return TakeNew")
    check("INVARIANT NoPromotion", witness="TakeOld Hold Promote Admit")
    check("INVARIANT NoSpareLoss", witness="TakeOld Hold Stop Drop")
    check("INVARIANT NoExpiry", witness="Prepare Tick Tick")
    check("INVARIANT NoLast", witness="Last")
    check("PROPERTY AcceptGate", "steal", "Prepare TakeOld")
    check("INVARIANT NewGate", "rush", "Prepare TakeNew")
    check("INVARIANT Capacity", "crowd", "TakeOld Hold Promote")
    check("INVARIANT Exclusive", "share", "Hold TakeNew")
    check("PROPERTY HeadGate", "late", "Stop Admit")
    check("PROPERTY NoRenewal", "renew", "Prepare Tick Repeat")
    check("INVARIANT LastRetired", "miss", "TakeOld Last")
    check("INVARIANT NoEarlyDrop", "early", "Prepare Drop")
