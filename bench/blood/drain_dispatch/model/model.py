"""Check the publication window and require each counterexample with pinned TLC."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(jar, gate, expected="", kind=""):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Dispatch.tla"), tmp)
        extra = "NoTimeout" if expected == "NoTimeout" else ""
        Path(tmp, "Dispatch.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Gate = "{gate}"
INVARIANTS Shape Protected NoSplit {extra}
PROPERTY Complete
''')
        result = subprocess.run(
            ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
             "-fp", "0", "-seed", "1", "Dispatch"], cwd=tmp, timeout=90, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    last = result.stdout.rsplit("State ", 1)[-1]
    if (marker not in result.stdout or bool(result.returncode) != bool(expected)
            or kind and f'overlap = "{kind}"' not in last):
        raise ValueError(result.stdout[-2800:])
    count = next(line for line in reversed(result.stdout.splitlines()) if "distinct states found" in line)
    print(gate, marker, kind or count, flush=True)


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    if sha256(jar.read_bytes()).hexdigest() != PIN:
        raise ValueError("use pinned TLC")
    check(jar, "ack")
    check(jar, "omit", "Protected", "early")
    check(jar, "index", "Protected", "early")
    check(jar, "ack", "NoTimeout", "expired")
    check(jar, "invert", "NoSplit", "published")
