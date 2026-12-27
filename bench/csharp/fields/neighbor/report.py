"""Replay all four shapes through the existing rotated four-copy CPU gate."""
from pathlib import Path
import sys
from unittest.mock import patch

from bench.csharp.buffered_head.cost import report as cost
from .build import ARMS, HERE


def report(folder):
    pins = (folder / "builds.txt").read_text().splitlines()
    stock, neighbor, length = [line.split()[2] for line in pins]
    cost.require(tuple(line.split()[0] for line in pins) == ARMS and
                 len({stock, neighbor, length}) == 3, "builds")
    cases = []
    print("mode shape path CPU_ns/head[stock candidate candidate stock] B/head gate")
    for mode in cost.MODES:
        with patch.object(cost, "SHAPES", (*cost.SHAPES, "distinct")):
            groups = cost.replay(cost.load(folder, mode), mode, stock, neighbor)
        for (shape, whole, n), slots in groups.items():
            cpu, passed, locked, jit = cost.score(slots)
            cases.append(([cpu[1], cpu[2], cpu[0], cpu[3]], passed))
            print(mode, shape, "host" if whole else "fields",
                  [round(v / (2 * n)) for v in cpu],
                  [round(v / (2 * n), 2) for v in cost.middle(slots, "allocated")],
                  passed and locked and not jit, "jit", jit)
    cost.verify(cost.RULE, cases)


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
