"""Check client ten's observation order and require the named counterexamples."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[8] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(rule, *, drop=False, witness=None):
    with TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Tenth.tla", tmp)
        Path(tmp, "Tenth.cfg").write_text(
            f"SPECIFICATION Spec\nCONSTANT DropSendGuard = {str(drop).upper()}\nINVARIANT {rule}\n")
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Tenth"],
            cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    out = result.stdout
    # TLC names every transition Step. Each adds exactly one named event.
    actions, previous = [], set()
    for state in re.findall(r"^seen = [{]([^}]*)[}]", out, re.M):
        names = set(re.findall(r'"(\w+)"', state))
        if names:
            [event] = names - previous
            actions.append(event)
        previous = names
    count = re.search(r"(\d+) states generated, (\d+) distinct states found", out)
    if witness:
        last, absent = witness
        ok = (result.returncode != 0 and f"Invariant {rule} is violated" in out
              and actions[-1:] == [last] and absent not in actions)
    else:
        ok = result.returncode == 0 and "No error has been found" in out
    if not ok or not count:
        raise RuntimeError(out[-3500:])
    print("guard removed" if drop else "ordinary", rule.replace("\n", " "),
          count[0], "expected counterexample" if witness else "passed",
          " -> ".join(actions), flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("NoOverlap ConnectedBeforeAdmit SendingBeforeAdmit\nPROPERTY Progress")
    check("ConnectedBeforeAccept", witness=("Accept", "ConnectReturn"))
    check("SentBeforeAdmit", witness=("Admit", "SendReturn"))
    check("LoggedBeforeVerify", witness=("Verify", "LogReply"))
    check("ConnectedBeforeAdmit", drop=True, witness=("Admit", "ConnectReturn"))
