"""Say which leads over one nginx process held in every round on every machine.

Pass one directory per machine, as the benchmark workflow leaves them. Each
holds CSV files from bench.scale.run named warm*.csv or cold*.csv. A .jsonl file
of the same name, from --details, adds what each request cost. --earlier compares
with archived runs on the same processor, and --json keeps every figure.
"""
import argparse
import collections
import csv
import json
from pathlib import Path
import statistics

from bench.scale.details import per_request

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


COSTS = (("user_us", "User CPU, µs", "{:.1f}"), ("system_us", "Kernel CPU, µs", "{:.1f}"),
         ("sleeps", "Times a server thread went to sleep", "{:.2f}"), ("preempted", "Times one was interrupted", "{:.3f}"),
         ("faults", "Page faults", "{:.3f}"), ("segments", "TCP segments, both directions", "{:.1f}"),
         ("client_us", "CPU of the load client, µs", "{:.1f}"), ("threads", "Server threads at the end", "{:.0f}"))


def details(folders):
    """What one request cost in each trial, by phase and case, then by server."""
    table = collections.defaultdict(lambda: collections.defaultdict(list))
    for folder in folders:
        # Only the plain directory. What bench.scale.collect saw under perf lies below it.
        for path in sorted(Path(folder).glob("*.jsonl")):
            for line in path.read_text().splitlines():
                row = json.loads(line)
                if "machine" not in row:
                    table[path.stem.split("-")[0], row["case"]][row["server"]].append(per_request(row))
    return table


def costs(table):
    lines = []
    for phase, title in (("warm", "Warmed up"), ("cold", "Just after launch")):
        for case in (case for case in CASES if (phase, case) in table):
            rows = table[phase, case]
            servers = [server for server in ORDER if server in rows]
            lines += [f"### {title}, {case}: what one request costs, median", "",
                      f"| | {' | '.join(servers)} |", "|---|" + "---:|" * len(servers)]
            for name, label, form in COSTS:
                found = [[row[name] for row in rows[server] if row[name] is not None] for server in servers]
                lines.append(f"| {label} | " + " | ".join(form.format(statistics.median(v)) if v else "" for v in found) + " |")
            lines.append("")
    return "\n".join(lines)


def processor(folder):
    for line in (Path(folder) / "machine.txt").read_text().splitlines():
        if line.startswith("Model name"):
            return line.split(":", 1)[1].strip()
    raise ValueError(f"{folder}/machine.txt names no processor")


def medians(folders):
    """One median per machine, by processor, phase, case, server and metric."""
    table = collections.defaultdict(list)
    for folder in folders:
        model = processor(folder)
        for (phase, case), rounds in load([folder]).items():
            for server in next(iter(rounds.values())):
                for metric, *_ in METRICS:
                    table[model, phase, case, server, metric].append(statistics.median(rows[server][metric] for rows in rounds.values()))
    return table


def against(now, before):
    """Compare only machines with the same processor. Their hosts can still differ, so a range is all this shows."""
    lines = []
    for model in sorted({key[0] for key in now}):
        if not any(key[0] == model for key in before):
            lines += [f"### {model}: no earlier run", ""]
            continue
        for metric, name, form, _ in METRICS:
            keys = [key for key in now if key[0] == model and key[1] == "warm" and key[4] == metric and key in before]
            cases = [case for case in CASES if any(key[2] == case for key in keys)]
            servers = [server for server in ORDER if any(key[3] == server for key in keys)]
            lines += [f"### {model}: {name}, this run and the range of {max((len(before[key]) for key in keys), default=0)} earlier machines", "",
                      f"| | {' | '.join(servers)} |", "|---|" + "---:|" * len(servers)]
            for case in cases:
                cells = []
                for server in servers:
                    key = model, "warm", case, server, metric
                    if key not in now or key not in before:
                        cells.append("")
                        continue
                    low, high, here = min(before[key]), max(before[key]), now[key]
                    shown = ", ".join(form.format(value) for value in here)
                    shown = shown if all(low <= value <= high for value in here) else f"**{shown}**"
                    cells.append(f"{shown} ({form.format(low)} to {form.format(high)})")
                lines.append(f"| {case} | " + " | ".join(cells) + " |")
            lines += ["", "Bold is outside the earlier range.", ""]
    return "\n".join(lines)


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("machine", nargs="+", type=Path)
    parser.add_argument("--earlier", nargs="*", type=Path, default=[], help="machine directories of archived runs")
    parser.add_argument("--json", type=Path, help="also write the medians and the costs here")
    args = parser.parse_args()
    speed, cost = load(args.machine), details(args.machine)
    print(report(speed))
    if cost:
        print(costs(cost))
    if args.earlier:
        print(against(medians(args.machine), medians(args.earlier)))
    if args.json:
        args.json.write_text(json.dumps(dict(
            speed=[dict(phase=phase, case=case, machine=machine, trial=trial, server=server, **row)
                   for (phase, case), rounds in speed.items() for (machine, trial), rows in rounds.items() for server, row in rows.items()],
            cost=[dict(phase=phase, case=case, server=server, **row)
                  for (phase, case), servers in cost.items() for server, rows in servers.items() for row in rows]), indent=1) + "\n")


if __name__ == "__main__":
    main()
