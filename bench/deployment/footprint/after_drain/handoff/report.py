"""Check the slot experiment using the original heap and six-order schedule."""
from hashlib import sha256
from pathlib import Path
from statistics import median
import subprocess
import sys

from . import allocations
from .. import report as frames
from ...accepts import report as costs
from ...report import read, require

HERE = Path(__file__).parent


def verify_builds(root, pins, trials):
    # The ordinary and instrumented processes must load the very same library.
    for key, digest in pins.items():
        require(sha256((root / key).read_bytes()).hexdigest() == digest, "heap build changed")
    for policy, arm in (("base", "stock"), ("four", "clear")):
        dll = root / arm / "ordinary"
        files = ("Store.dll", "Http11.dll", "Store.runtimeconfig.json")
        digest = sha256(b"".join((dll / f).read_bytes() for f in files)).hexdigest()
        require(digest == next(r["build"] for r in trials if r["policy"] == policy), "timing build")
        require(sha256((dll / "Http11.dll").read_bytes()).hexdigest() == pins[arm + "/host/Http11.dll"],
                "different diagnostic library")


def paired(rows):
    costs.trials(rows)
    print("measured / total GETs", sum(r["load"]["checked"] for r in rows),
          sum(r["load"]["checked"] + r["load"]["warmup"] for r in rows))
    for case in costs.timing.CASES:
        arms = [[costs.measures(r) for r in rows if r["case"] == case and r["policy"] == a]
                for a in ("base", "four", "repeat")]
        for i, name in enumerate(("CPU us/GET", "PSS MiB", "p99 us", "GET/s")):
            cells = [tuple(sample[i] for sample in arm) for arm in arms]
            triples = list(zip(*cells, strict=True))
            changes = [200 * b / (a + c) - 100 for a, b, c in triples]
            spread = [200 * abs(a - c) / (a + c) for a, b, c in triples]
            print(case, name, *(round(median(col), 2) for col in cells),
                  "paired %", [round(p, 2) for p in changes], "median", round(median(changes), 2),
                  "below both", sum(b < min(a, c) for a, b, c in triples),
                  "max stock spread %", round(max(spread), 2))


def replay(root):
    pins, rows = frames.read(root)
    trials = read(root / "timing.jsonl")
    if root != HERE:
        verify_builds(root, pins, trials)
    frames.heaps(rows)
    allocations.replay(root)
    for model, trace in (("previous_peer", "observed.trace"), ("accept_retry", "retry.trace")):
        path = root / trace
        if model == "previous_peer":
            require(path.read_text() == "\n".join(frames.trace(pins, rows)) + "\n", "changed frame marks")
        else:
            lines = path.read_text().splitlines()
            hashes = [line.split()[-1] for line in lines if line.startswith("-- Http11.dll sha256 ")]
            require(len(hashes) == len(set(hashes)) == 3 and
                    hashes[:2] == [pins[arm + "/host/Http11.dll"] for arm in ("stock", "clear")],
                    "different recovery builds")
        subprocess.run(["vigil/bin/vigil", "judge", f"vigil/models/{model}.vigil", path, "--unit", "ms"],
                       check=True, timeout=60)
    paired(trials)


if __name__ == "__main__":
    replay(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
