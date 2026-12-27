"""Allow any ready side to move to the pool, regardless of recent batch cost."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

from .build import ROOT, change

QUEUE = r'''Queue(c) == /\ holder = "none" /\ c \in found
            /\ found' = found \ {c}
            /\ at' = [at EXCEPT ![c] = IF Fault = "skip" THEN "await" ELSE "pool"]
            /\ UNCHANGED <<holder, state, report, sent, unread>>

'''
TEMPORAL = "Temporal properties were violated"
MEMORY = "Invariant Remembered is violated"


def run():
    jar = Path(os.environ["TLC_JAR"]).resolve()
    if hashlib.sha256(jar.read_bytes()).hexdigest() != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
        raise ValueError("unexpected TLC jar")
    model = (ROOT / "tla/SocketWatch.tla").read_text()
    config = (ROOT / "tla/SocketWatch.cfg").read_text()
    model = change(model, "Next == ", QUEUE + "Next == ")
    model = change(model, "Send(c) \\/ Take(c)", "Send(c) \\/ Queue(c) \\/ Take(c)")
    for fault, expected in (("none", "No error has been found"), ("skip", TEMPORAL),
                            ("forgetReport", MEMORY), ("armBlind", MEMORY),
                            ("keepBatch", TEMPORAL), ("noTakeOver", TEMPORAL)):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "SocketWatch.tla").write_text(model)
            (root / "SocketWatch.cfg").write_text(change(config, '"none"', f'"{fault}"'))
            trial = subprocess.run(["java", "-Xmx160m", "-XX:+UseSerialGC", "-XX:ActiveProcessorCount=1",
                                    "-XX:TieredStopAtLevel=1", "-cp", jar, "tlc2.TLC",
                                    "-workers", "1", "-seed", "295", "SocketWatch"], cwd=root,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)
            if expected not in trial.stdout or (trial.returncode == 0) != (fault == "none"):
                raise ValueError(trial.stdout[-1500:])
            summary = next(x for x in reversed(trial.stdout.splitlines()) if "distinct states found" in x)
            print(fault, expected, summary, flush=True)
            if fault == "skip":
                for line in trial.stdout.splitlines():
                    if line.startswith(("State ", "/\\ ", "Back to state", "Error: Stuttering")):
                        print(line)


if __name__ == "__main__":
    run()
