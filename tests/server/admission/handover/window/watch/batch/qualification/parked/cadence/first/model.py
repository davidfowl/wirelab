"""Check the bounded dispatch orders and join complete native orders to TLC states."""
from hashlib import sha256
import os
from pathlib import Path
import re
from shutil import copy
from subprocess import PIPE, STDOUT, run
import sys
from tempfile import TemporaryDirectory

from .....departures.model import PIN
from .replay import HERE, read, review, require


def check(jar, mode, count, fault="none", invariant="Safe"):
    with TemporaryDirectory() as folder:
        copy(HERE / "First.tla", folder)
        Path(folder, "First.cfg").write_text(f'''SPECIFICATION Spec
CONSTANTS Mode = "{mode}" Arrivals = {count} Fault = "{fault}"
INVARIANT {invariant}
''')
        result = run(["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                      f"-Djava.io.tmpdir={folder}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                      "-fp", "0", "-seed", "1", "-dump", "paths", "First"], cwd=folder,
                     text=True, stdout=PIPE, stderr=STDOUT, timeout=90)
        dump = Path(folder, "paths.dump").read_text()
    negative = fault != "none" or invariant == "Reusable"
    marker = f"Invariant {invariant} is violated" if negative else "No error has been found"
    require(bool(result.returncode) == negative and marker in result.stdout, result.stdout[-1500:])
    states = {}
    for state in dump.split("State ")[1:]:
        [events] = re.findall(r"path = <<(.*?)>>", state)
        path = "".join(re.findall(r'"([ABPH])"', events))
        [closed] = re.findall(r"close = (TRUE|FALSE)", state)
        if len(path) == 4:
            states[path] = closed == "TRUE"
    print(mode, count, fault, marker, len(dump.split("State ")) - 1, states)
    if negative:
        last = result.stdout.rsplit("State ", 1)[-1]
        require("close = TRUE" in last and "<Hand " in last, "wrong counterexample")
    return states


def main(paths):
    jar = Path(os.environ["TLC_JAR"]).resolve()
    require(sha256(jar.read_bytes()).hexdigest() == PIN, "use pinned TLC")
    checked = {}
    for mode, count in (("before", 3), ("after", 2), ("after", 3), ("dispatch", 3)):
        checked[mode, count] = check(jar, mode, count)
    require(set(checked["dispatch", 3].values()) == {True, False}, "worker scheduling choice missing")
    check(jar, "before", 3, "early")
    check(jar, "after", 2, "empty")
    check(jar, "dispatch", 3, invariant="Reusable")
    for path in paths:
        _, traces, _ = review(read(path))
        for name, count, order, closed in traces:
            require(checked[name, count][order] == closed, "native and TLC decisions differ")
        print(path.name, len(traces), "native orders matched")


if __name__ == "__main__":
    main([Path(p) for p in sys.argv[1:]] or [HERE / "first.jsonl", HERE / "repeat.jsonl"])
