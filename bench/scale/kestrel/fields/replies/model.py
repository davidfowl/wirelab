"""Race two independent selections under the fixed response ownership rule."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...dated.model.check import JAR, PIN

HERE = Path(__file__).resolve().parent


def check(fault, picks):
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Replies.tla", tmp)
        Path(tmp, "Replies.cfg").write_text(
            f'SPECIFICATION Spec\nCONSTANT Fault = "{fault}"\nINVARIANT Correct\nPROPERTY Progress\n')
        result = subprocess.run([
            "java", f"-Djava.io.tmpdir={tmp}", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
            "-Xmx128m", "-cp", str(JAR), "tlc2.TLC", "-workers", "1", "-fp", "0", "-seed", "1", "Replies"
        ], cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    output = result.stdout
    if picks:
        actions = re.findall(r"^State \d+: <(\w+)", output, re.M)
        if (not result.returncode or "Invariant Correct is violated" not in output or
                actions != ["Initial", *(["Pick"] * picks), "Write"]):
            raise ValueError(output[-2000:])
        print(fault, " -> ".join(actions))
    elif result.returncode or "No error has been found" not in output:
        raise ValueError(output[-2000:])
    print(fault, next(line for line in reversed(output.splitlines()) if "distinct states found" in line))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check("none", 0)
    check("alias", 1)
    check("overwrite", 2)
