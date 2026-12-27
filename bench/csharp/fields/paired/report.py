"""Recheck the split probe and CPU evidence on the same two library identities."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import re
import subprocess
from unittest.mock import patch

from bench.csharp.buffered_head.check import HERE as BASE, amounts, check, load, require
from bench.csharp.buffered_head.cost import report as cost
from .build import ARMS, PIN, FIXTURE, ROOT, sources

HERE = Path(__file__).parent


def builds(folder, verify_source=False):
    manifest = [line.split() for line in (folder / "builds.txt").read_text().splitlines()]
    if verify_source:
        def read(path):
            return subprocess.check_output(["git", "show", f"{PIN}:{path}"], cwd=ROOT, text=True)
        server = read("src/csharp/Server.cs")
        probe = read(FIXTURE + "/Collect.cs.in")
    result = {}
    for arm, (label, source, library) in zip(ARMS, manifest, strict=True):
        require(label == arm and all(re.fullmatch("[0-9a-f]{64}", s) for s in (source, library)), "build")
        if verify_source:
            actual = sources(server, probe, arm)[0]
            require(source == sha256(actual.encode()).hexdigest(), "server source")
        result[arm] = library
    require(len(set(result.values())) == len(ARMS), "builds")
    return result


def split(rows, ids, controls=BASE):
    previous, _ = check(controls)
    for row, arm in zip(rows, ARMS[:2], strict=True):
        require(row["arm"] == arm and row["library"] == ids[arm] and row["check"] == previous["check"],
                "split assembly")
    base, combined = map(amounts, rows)
    require(all(x <= y for x, y in zip(combined, base)), "split allocation")
    return [[n / 8192 for n in series] for series in (base, combined)]


def evaluate(slots):
    cpu, faster, locked, jit = cost.score(slots)
    lost = min(cpu[1:3]) > max(cpu[0], cpu[3])
    return cpu, faster and locked and jit == 0, lost, locked, jit


def report(folder, verify_source=False, controls=BASE):
    ids = builds(folder, verify_source)
    trials = (folder / "checks.txt").read_text().splitlines()
    expected = "18 requests passed at widths 1, 17 and 8192 with full and projected fields."
    require(trials == ["stock " + expected, "neighbor " + expected, "length-only mismatch caught"],
            "functional controls")
    print("split B/request", split(load(folder / "split.jsonl"), ids, controls))
    cases = []
    eligible = True
    print("mode shape path CPU_ns/head[stock combined combined stock] B/head pass loss allocation_ok jit")
    for mode in cost.MODES:
        with patch.object(cost, "SHAPES", (*cost.SHAPES, "distinct")):
            groups = cost.replay(cost.load(folder, mode), mode, ids["stock"], ids["neighbor"])
        for (shape, whole, n), slots in groups.items():
            cpu, passed, lost, locked, jit = evaluate(slots)
            cases.append(([cpu[1], cpu[2], cpu[0], cpu[3]], cost.score(slots)[1]))
            if mode == "control":
                eligible &= not passed
            elif whole:
                eligible &= not lost and locked and jit == 0 and (shape != "many" or passed)
            print(mode, shape, "host" if whole else "fields",
                  [round(v / (2 * n)) for v in cpu],
                  [round(v / (2 * n), 2) for v in cost.middle(slots, "allocated")],
                  passed, lost, locked, jit)
    cost.verify(cost.RULE, cases)
    print("qualifies for socket trial", eligible)
    return eligible


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("folder", nargs="?", type=Path, default=HERE)
    parser.add_argument("--check-source", action="store_true")
    parser.add_argument("--controls", type=Path, default=BASE, help="§673 split controls for local rebuilds")
    args = parser.parse_args()
    report(args.folder, args.check_source, args.controls)
