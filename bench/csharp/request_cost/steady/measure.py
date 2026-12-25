"""Compare early and late 64 KiB request intervals on reused connections."""
import argparse
import csv
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from run import build, launch, order, prepare_probe, replace

GROUPS = 8
SHORT = 15
LONG = 40
BATCH = 16


def prepare(folder, trials):
    # Reuse the exact 16-request handler, transport, warmup and timed block.
    prepare_probe(folder)
    shutil.copyfile(HERE / "Interval.cs.in", folder / "Interval.cs")
    path = folder / "ReuseProbe.cs"
    code = replace(path.read_text(), 'cpu_ticks,wall_ticks"',
                   'cpu_ticks,wall_ticks,gen0,gen1,gen2,pause_ticks,methods,jit_ticks"')
    code = replace(code, "trial <= 5", f"trial <= {trials}")
    code = replace(code, "var cpu = process.TotalProcessorTime;", """var start = Interval.Read();
                var cpu = process.TotalProcessorTime;""")
    code = replace(code, "cpu = process.TotalProcessorTime - cpu;", """cpu = process.TotalProcessorTime - cpu;
                var end = Interval.Read();""")
    code = replace(code, '{elapsed.Ticks}"', '{elapsed.Ticks},{end.Since(start)}"')
    path.write_text(code)


def schedule(trials):
    for group in range(1, GROUPS + 1):
        tiers = ("default", "off") if group % 2 else ("off", "default")
        for tier in tiers:
            if trials == LONG and tier == "off":
                continue
            for position, name in enumerate(order(group - 1), 1):
                yield group, tier, position, name


def check(row, trial, index):
    mode = "reader" if (trial + index) % 2 == 0 else "buffered"
    if (row["trial"], row["mode"], row["bytes"], row["framing"], row["requests"]) != (
            str(trial), mode, "65536", "fixed", "4096"):
        raise ValueError(row)
    if min(int(row[k]) for k in ("cpu_ticks", "wall_ticks", "managed_bytes")) <= 0:
        raise ValueError(row)
    if min(int(row[k]) for k in ("gen0", "gen1", "gen2", "pause_ticks", "methods", "jit_ticks")) < 0:
        raise ValueError(row)


def measure(work, trials):
    with (work / "samples.csv").open("x") as file:
        writer = None
        for group, tier, position, name in schedule(trials):
            rows = launch(work, name, tier, BATCH)
            if len(rows) != trials * 2:
                raise ValueError("Incomplete process")
            for i, row in enumerate(rows):
                check(row, i // 2 + 1, i % 2)
                sample = dict(group=group, tier=tier, position=position, build=name, batch=BATCH, **row)
                if writer is None:
                    writer = csv.DictWriter(file, fieldnames=list(sample), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(sample)
            file.flush()
            print(group, tier, position, name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new or empty directory")
    parser.add_argument("--extended", action="store_true", help="40 trials under ordinary tiering only")
    args = parser.parse_args()
    trials = LONG if args.extended else SHORT
    args.work.mkdir(exist_ok=True)
    build(args.work, lambda folder: prepare(folder, trials))
    measure(args.work, trials)
