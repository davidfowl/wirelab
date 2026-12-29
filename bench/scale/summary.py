"""Say which leads over one nginx process held in every round on every machine.

Pass one directory per machine, as the benchmark workflow leaves them. Each
holds CSV files from bench.scale.run named warm*.csv or cold*.csv.
"""
import argparse
import collections
import csv
from pathlib import Path
import statistics

OURS = ("Rattle", "Blood", "C#", "C# AOT", "C# file", "Blood file", "Rattle file", "C17")
ORDER = (*OURS, "nginx", "nginx x4", "nginx copy", "Go", "Node", "Kestrel", "Kestrel AOT")
CASES = ("3 B", "64 KiB", "1 MiB", "100 open", "1000 open", "browser")
METRICS = (("rps", "Requests per second", "{:,.0f}", 1), ("cpu_us_per_request", "CPU µs per request", "{:,.1f}", -1))


def load(folders):
    """Rows by phase and case, then by machine and round, then by server."""
    table = collections.defaultdict(lambda: collections.defaultdict(dict))
    for folder in folders:
        for path in sorted(Path(folder).rglob("*.csv")):
            phase = path.stem.split("-")[0]
            if phase not in ("warm", "cold"):
                raise ValueError(f"unexpected file {path}")
            with path.open() as stream:
                for row in csv.DictReader(stream):
                    rows = table[phase, row["case"]][Path(folder).name, row["trial"]]
                    if row["server"] in rows:
                        raise ValueError(f"{path} repeats {row['server']} in round {row['trial']}")
                    rows[row["server"]] = {metric: float(row[metric]) for metric, *_ in METRICS}
    for key, rounds in table.items():
        servers = {frozenset(rows) for rows in rounds.values()}
        if len(servers) != 1 or "nginx" not in next(iter(servers)):
            raise ValueError(f"incomplete round in {key}")
    return table


def verdict(ratios, better):
    """A lead counts only when every round on every machine shows it."""
    wins = sum((ratio - 1) * better > 0 for ratio in ratios)
    if wins == len(ratios):
        return "ahead"
    losses = sum((ratio - 1) * better < 0 for ratio in ratios)
    return "behind" if losses == len(ratios) else f"{wins} of {len(ratios)}"


def report(table):
    lines = []
    for phase, title in (("warm", "Warmed up"), ("cold", "Just after launch")):
        cases = [case for case in CASES if (phase, case) in table]
        if not cases:
            continue
        for metric, name, form, better in METRICS:
            servers = [s for s in ORDER if all(s in next(iter(table[phase, c].values())) for c in cases)]
            lines += [f"### {title}: {name}, median", "", f"| | {' | '.join(servers)} |", "|---|" + "---:|" * len(servers)]
            for case in cases:
                rounds = table[phase, case].values()
                lines.append(f"| {case} | " + " | ".join(
                    form.format(statistics.median(rows[s][metric] for rows in rounds)) for s in servers) + " |")
            ours = [s for s in servers if s in OURS]
            lines += ["", f"Against one nginx process in the same round. Lowest to highest ratio, and in how many rounds ours was better:", "",
                      f"| | {' | '.join(ours)} |", "|---|" + "---|" * len(ours)]
            for case in cases:
                cells = []
                for server in ours:
                    ratios = [rows[server][metric] / rows["nginx"][metric] for rows in table[phase, case].values()]
                    cells.append(f"{min(ratios):.2f} to {max(ratios):.2f}, {verdict(ratios, better)}")
                lines.append(f"| {case} | " + " | ".join(cells) + " |")
            lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("machine", nargs="+", type=Path)
    print(report(load(parser.parse_args().machine)))
