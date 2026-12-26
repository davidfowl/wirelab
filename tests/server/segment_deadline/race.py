"""Check the two post-send samples separately from exchange admission."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[3] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(fault, rule, witness=None):
    spec = "Base" if rule == "Progress" else "Spec"
    config = f'''SPECIFICATION {spec}
CONSTANT Fault = "{fault}"
INVARIANT Gate
PROPERTY Progress
'''
    if rule != "Progress":
        config += f"INVARIANT {rule}\n"
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "SegmentRace.tla", folder)
        Path(folder, "SegmentRace.cfg").write_text(config)
        run = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "SegmentRace"], cwd=folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = run.stdout
    verdict = ("Temporal properties were violated" if rule == "Progress" else
               f"Invariant {rule} is violated" if witness else "No error has been found")
    if verdict not in output or bool(run.returncode) != bool(witness):
        raise ValueError(output[-3000:])
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)[1:]
    if witness and not witness(actions, output):
        raise ValueError(output[-3000:])
    count = next(line for line in output.splitlines() if "distinct states found" in line)
    print(fault, rule, verdict, count, actions, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check("current", "Sampled")
    check("old", "Gate")
    check("old", "Sampled", lambda a, _: a in (
        ["Tick", "Clock", "Poll"], ["Clock", "Stop", "Poll"], ["Stop", "Clock", "Poll"]))
    check("strict", "Sampled", lambda a, _: a == ["Tick", "Clock", "Poll"])
    check("omitStop", "Sampled", lambda a, _: a in (
        ["Clock", "Stop", "Poll"], ["Stop", "Clock", "Poll"]))
    check("current", "NoLateStop", lambda a, _: a in (
        ["Clock", "Poll", "Stop", "Recheck", "Finish"],
        ["Clock", "Poll", "Recheck", "Stop", "Finish"]))
    check("current", "NoLateTick", lambda a, _: a in (
        ["Clock", "Tick", "Poll", "Recheck"], ["Clock", "Poll", "Tick", "Recheck"]))
    check("current", "Progress", lambda a, text: "Stuttering" in text)
