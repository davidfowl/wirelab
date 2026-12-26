"""Check publication bounds and require the mixed writer 2 counterexamples."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from ....model.check import JAR, PIN


def check(claim="", *terms, consume=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Reports.tla"), work)
        Path(work, "Reports.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT Consume = {str(consume).upper()}
INVARIANTS Evidence {claim}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Reports"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    expected = "Evidence" if consume else claim
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    last = output.rsplit("State ", 1)[-1]
    if (bool(run.returncode) != bool(expected) or marker not in output
            or not all(term in last for term in terms)):
        raise ValueError(output[-3000:])
    count = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print(marker, terms or count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    same = ('body = "full"', "pending = 14", "seen = 3")
    check("MustFail", 'result = "written"', *same)
    check("MustSucceed", 'result = "interrupted"', *same)
    check("SuccessVisible", 'result = "written"', "pending = 0")
    check("ReturnBeforeRead", "seen = 2")
    check("ShortMeansEmpty", 'body = "short"', "seen = 0")
    check("", "pending = 9", "lower = 10", consume=True)
