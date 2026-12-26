"""Exhaust the controls and check actual TLC witness orders."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(hold, violation="", sample="", result="", post=""):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Decision.tla"), work)
        Path(work, "Decision.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Hold = "{hold}"
INVARIANTS Evidence {violation}
PROPERTY Progress
''')
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-fp", "0", "Decision"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if not violation:
        if run.returncode or "No error has been found" not in output:
            raise RuntimeError(output[-3000:])
        print(hold, next(s for s in reversed(output.splitlines()) if "distinct states found" in s))
        return

    last = output.rsplit("State ", 1)[-1]
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    pending = violation == "NoPending"
    fields = dict(phase=result, sample=sample, post=post, client="interrupted 3",
                  lines="3" if pending else "3 then 2")
    if (not run.returncode or f"Invariant {violation} is violated" not in output
            or "released = TRUE" not in last
            or any(f'{key} = "{value}"' not in last for key, value in fields.items())):
        raise RuntimeError(output[-3000:])

    def order(*steps):
        if [a for a in actions if a in steps] != list(steps):
            raise RuntimeError(f"{violation} expected {steps}, got {actions}")

    order("Socket", "Body", "EOF", "Observe")
    order("Expire", "Callback")
    order("Expire", "Report3", "Observe")
    order("Socket", "Check", "Witness", "Release", "EOF")
    if pending:
        order("Cancel", "EOF")
        order("Check", "Witness", "Callback")
        order("Check", "Cancel")
        if "Complete" in actions or "Report2" in actions:
            raise RuntimeError(actions)
    else:
        order("Report3", "Report2")
        order("Release", "Complete", "Report2")
        if result == "interrupted":
            order("Expire", "Cancel", "Check")
            order("Callback", "Check")
        else:
            order("Check", "Cancel")
            if sample == "written":
                order("Complete", "Callback")
            elif post == "before":
                order("Witness", "Callback", "Release", "Complete")
            else:
                order("Callback", "Witness", "Complete")
    print(hold, violation, "rejected", " -> ".join(actions))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    for mode in ("check", "commit", "report", "lease"):
        check(mode)
    check("check", "NoInterrupted", "pending", "interrupted", "failed")
    check("commit", "NoCommitted", "pending", "written", "before")
    check("report", "NoReported", "written", "written", "before")
    check("report", "NoLateMarker", "pending", "written", "after")
    for mode in ("lease", "report"):
        check(mode, "NoPending", "pending", "passed", "before")
