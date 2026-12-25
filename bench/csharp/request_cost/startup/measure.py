"""Run #34's isolated and interleaved upload trials with default tiering."""
import argparse
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pulls.measure import GROUPS, OFFSETS, prepare as prepare_pulls, save
from run import REVISIONS, build, launch, replace

VERSIONS = {
    "base": REVISIONS["base"],
    "candidate": "9426e139bf272a767189a815407d3717553ac328",
    "parent": "777702dfa61f4d77df6a23348608071fd8934ed9",
}
BUILDS = ("candidate", "parent", "candidate2", "parent2")
WIDTHS = {"isolated": (0,), "mixed": (0, 256)}
TRIALS = 32
REQUESTS = 1024


def prepare(folder):
    # One executable for both workloads. The original warmup runs 16
    # connections of 16 validated requests for each enabled width.
    prepare_pulls(folder)
    path = folder / "ReuseProbe.cs"
    text = replace(path.read_text(), "int[] widths = [0, 8192, 1024, 256];",
                   '''int[] widths = Environment.GetEnvironmentVariable("HTTP11_WORKLOAD") switch
            {
                "isolated" => [0],
                "mixed" => [0, 256],
                _ => throw new InvalidOperationException("Unknown workload")
            };''')
    path.write_text(replace(text, "int[] positions = [0, 1, 3, 2];",
                            "int[] positions = widths.Length == 1 ? [0] : [0, 1];"))


def schedule():
    # Rotate the same four launch positions as #33 within each workload.
    for group in range(1, GROUPS + 1):
        for workload in (WIDTHS if group % 2 else reversed(WIDTHS)):
            for position, offset in enumerate(OFFSETS, 1):
                yield group, workload, position, BUILDS[(group - 1 + offset) % len(BUILDS)]


def samples(work):
    for group, workload, position, name in schedule():
        with patch.dict("os.environ", HTTP11_WORKLOAD=workload):
            rows = launch(work, name.removesuffix("2"), "default", 16)
        widths = WIDTHS[workload]
        expected = ((trial, width, REQUESTS) for trial in range(1, TRIALS + 1)
                    for width in (widths if trial % 2 else reversed(widths)))
        for row, interval in zip(rows, expected, strict=True):
            if tuple(int(row[key]) for key in ("trial", "width", "requests")) != interval:
                raise ValueError(f"Unexpected interval in group {group} {workload} {name}: {row}")
            yield dict(group=group, workload=workload, position=position, build=name, **row)
        print(group, workload, position, name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", required=True, type=Path, help="new directory for builds and samples.csv")
    work = parser.parse_args().measure.resolve()
    work.mkdir()
    build(work, prepare, VERSIONS)
    save(work / "samples.csv", samples(work))
