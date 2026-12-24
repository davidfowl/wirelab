"""Run a balanced .NET writer comparison with an identical-binary control."""
import argparse
import csv
import os
from pathlib import Path
import sys

from bench.library import measure, PER_CONNECTION, PORTS

# Each build occupies each position and follows each other build once per block.
BUILDS = ("before", "bridge", "after", "repeat")


def order(trial):
    return [BUILDS[(trial + i) % 4] for i in (0, 1, 3, 2)]


def verify(root):
    for name in ("Store.dll", "Http11.dll"):
        before, bridge, after = [(root / build / name).read_bytes() for build in BUILDS[:3]]
        if before == after or bridge != (before if name == "Store.dll" else after):
            raise ValueError(f"unexpected binary in {name} comparison")
    for name in ("Store.deps.json", "Store.runtimeconfig.json"):
        if len({(root / build / name).read_bytes() for build in BUILDS[:3]}) != 1:
            raise ValueError(f"runtime setup differs in {name}")


def counters(pid):
    # Linux process counters include all threads. Switch counts miss retired threads.
    proc = Path(f"/proc/{pid}")
    user, system = map(int, (proc / "stat").read_text().rsplit(")", 1)[1].split()[11:13])
    voluntary = involuntary = 0
    for thread in (proc / "task").iterdir():
        try:
            status = (thread / "status").read_text().splitlines()
        except (ProcessLookupError, FileNotFoundError):
            continue
        for line in status:
            if line.startswith("voluntary_ctxt_switches:"):
                voluntary += int(line.split()[1])
            elif line.startswith("nonvoluntary_ctxt_switches:"):
                involuntary += int(line.split()[1])
    return user, system, voluntary, involuntary


def compare(root, blocks, warmup, rounds, mode):
    paired = mode == "paired"
    if not paired:
        verify(root)
    for trial in range(4 * blocks):
        for size in (None, 65536):
            labels = ["default", "inline"] if paired else order(trial)
            if paired and trial % 2:
                labels.reverse()
            for position, label in enumerate(labels, 1):
                build = "after" if label == "repeat" else label
                runtime = label if paired else mode
                binary = root if paired else root / build / "Store.dll"
                command = ["dotnet", str(binary), str(PORTS["C#"])]
                if runtime == "inline":
                    command = ["env", "DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1", *command]
                samples = []
                result = measure("C#", command, warmup, rounds, body_size=size,
                                 snapshot=lambda pid: samples.append(counters(pid)))
                start, end = samples
                user, system, voluntary, involuntary = [b-a for a, b in zip(start, end)]
                yield dict(mode=runtime, trial=trial+1, position=position,
                           build="current" if paired else label, body_bytes=size or 3,
                           warmup=warmup*PER_CONNECTION, **result, ticks_per_sec=os.sysconf("SC_CLK_TCK"),
                           user_ticks=user, system_ticks=system, voluntary=voluntary, involuntary=involuntary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="build directory, or a Store.dll with --mode paired")
    parser.add_argument("--blocks", type=int, default=2)
    parser.add_argument("--rounds", type=int, default=32)
    parser.add_argument("--warmup", type=int, default=16)
    parser.add_argument("--mode", choices=["default", "inline", "paired"], default="default")
    args = parser.parse_args()
    if not __debug__ or min(args.blocks, args.rounds, args.warmup) < 1:
        parser.error("use positive counts and run without -O")
    if "DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS" in os.environ:
        parser.error("unset DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS")
    writer = None
    for row in compare(args.root.resolve(), args.blocks, args.warmup, args.rounds, args.mode):
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()
