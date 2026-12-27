"""An incomplete comparison is never a passing pair, even if the missing arm is repeated."""
from unittest.mock import patch

from ..burst.replay import verify
from ..fixed_phases.capture import PLAN
from ..report import require
from ..stage_pages.replay import paired
from ..worker_spans import replay as spans
from .capture import ARMS, HERE, pins


def check(root=HERE / "interrupted"):
    require((root / "first.rc").read_text().strip() == "1" and
            (root / "error.txt").read_text().strip().endswith("PollBusy: expected all workers polling"),
            "lost failed scan")
    data = root / "first"
    require(not (data / "order.jsonl").read_bytes(), "unfinished order")
    raw = paired.load(data / "inherit")
    (attempt,), rows, cuts = raw
    flags = paired.records(data / "inherit.jsonl")
    hashes = pins()
    require((attempt["build"], attempt["sha256"], attempt["start"]) ==
            ("stage", hashes["stage"], 0), "interrupted identity")
    flag = dict(mode="inherit", client=1, listener=1, launcher=hashes["launch"])
    require(flags == [flag | dict(build=arm, phase=phase)
                      for arm, n in zip(ARMS, (3, 1), strict=True)
                      for phase in ["start"] + n*["quiet"]], "lost start or interrupted cut")
    verdict = verify(rows, attempt, work_plan={"fixed": PLAN})
    require(verdict["served"] == 144 and verdict["misses"] == 1 and not verdict["over"] and
            [r["quiet_kib"] for r in rows] == [2716, 2760, 4840], "lost quiet miss")
    with (patch.object(paired, "ARMS", ARMS), patch.object(paired, "PINS", hashes),
          patch.object(paired.gate.cold, "PLAN", {"fixed": PLAN})):
        try:
            paired.block(raw, flags, "inherit", False)
        except ValueError as exc:
            require("shorter" in str(exc), "wrong incomplete-pair rejection")
        else:
            raise ValueError("accepted incomplete pair")
    regions = paired.records(root / "first-regions.jsonl")
    bands = paired.records(root / "first-bands.jsonl")
    for i, (cut, row, region, sample) in enumerate(zip(cuts, rows, regions, bands, strict=True)):
        require(cut["quiet_kib"] == row["quiet_kib"] and cut["build"] == "stage" and
                cut["period"] == i, "interrupted quiet order")
        paired.gate.cold.check(row)
        spans.part(region, sample, cut, i)
    print("Interrupted joint inherit rejected, stage quiet miss 2716 2760 4840, shared scan incomplete")


if __name__ == "__main__":
    check()
