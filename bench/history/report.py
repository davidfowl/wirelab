"""Rebuild the GitHub table and analysis CSV from retained store GET trials."""
import argparse
import csv
from collections import Counter
from datetime import datetime
from io import StringIO
import json
import re
from statistics import median

from .capture import ALL, HERE, PROJECT, digest, text
from .samples import read


# Keep the recorded runs immutable. Link to the corresponding WireLab commit.
SOURCE_LINKS = {
    "c8d92264c09411f765db1bcbdaad7e857be25c05": "3f14bd89b22b9862d0e3dedd13c80c62cc467a6b",
    "154b661fa26a771f9b7035886eaf92e0d7a3b3b1": "d5bd19913ec6c4c48d79dc1f0f06f72ce397e3a4",
    "c9c125ffb9c6accdf367bc50809ac8ed4d8b90b4": "78b71f312943a19367e6e04e017676f0acc30333",
}


def validate(record):
    if record["version"] != 1 or record["status"] not in {"complete", "failed", "running"}:
        raise ValueError("unexpected capture format")
    if record["servers"] not in (ALL, PROJECT) or not record["note"].strip():
        raise ValueError("missing servers or provenance")
    if not re.fullmatch("[a-f0-9]{40}", record["source"]):
        raise ValueError("missing source revision")
    host = record["host"]
    required_host = {"system", "kernel", "arch", "affinity", "python", "sdk", "runtimes"}
    if record["servers"] == ALL:
        required_host.update({"go", "node", "nginx"})
    if not all(host.get(key) for key in required_host):
        raise ValueError("missing host metadata")
    binaries = record["binaries"]
    required = {"Store.dll", "Http11.dll", "Blood", "Rattle", "verdict"}
    if record["servers"] == ALL:
        required.update({"Origin.dll", "Go", "Node", "nginx", "origin.mjs"})
    if (set(binaries) != required or binaries["Rattle"] != binaries["verdict"] or
            not all(re.fullmatch("[a-f0-9]{64}", h) for h in binaries.values())):
        raise ValueError("inconsistent artifact identities")
    if record["status"] == "complete":
        if (record.get("exit") != 0 or
                datetime.fromisoformat(record["finished"]) < datetime.fromisoformat(record["started"])):
            raise ValueError("bad completion record")
        expected = ["python", "-m", "bench.library", "--lanes", str(record["lanes"]),
                    "--trials", str(record["trials"]), "--rounds", str(record["requests"] // 64),
                    "--warmup", str(record["warmup"] // 64)]
        cmd = record["command"]
        if record["servers"] == ALL:
            if len(cmd) != len(expected) + 4 or not cmd[-3] or not cmd[-1]:
                raise ValueError("missing reference paths")
            expected += ["--go-origin", cmd[-3], "--nginx", cmd[-1]]
        if cmd != expected:
            raise ValueError("command does not match workload")


def records(root):
    for record in json.loads((root / "legacy.json").read_text()):
        yield record["name"], record, "../" + record["path"], "legacy.json"
    runs = root / "runs"
    if runs.exists():
        captures = []
        for folder in runs.iterdir():
            if not folder.is_dir():
                continue
            manifest = folder / "manifest.json"
            record = json.loads(manifest.read_text())
            validate(record)
            base = "runs/" + folder.name + "/"
            captures.append((folder.name, record, base + "trials.csv", base + "manifest.json"))
        # Capture IDs are user-chosen. Order by UTC start, even across different prefixes.
        yield from sorted(captures, key=lambda row: (row[1]["started"], row[0]))


def summary(rows):
    def mid(key):
        return median(r[key] for r in rows)

    rates = [row["rps"] for row in rows]
    return dict(rps=median(rates), min_rps=min(rates), max_rps=max(rates),
                cpu_us=mid("cpu_us_per_request"), peak_kib=mid("peak_kib"),
                p50_us=mid("p50_us"), p99_us=mid("p99_us"))


def round_leads(data, metric):
    """Each validated list has one observation per round in trial order."""
    leads = Counter()
    for rows in zip(*data.values(), strict=True):
        best = min(row[metric] for row in rows)
        leads.update(server for server, row in zip(data, rows, strict=True) if row[metric] == best)
    return leads


def quota_note(host):
    before, after = host.get("cpu_before"), host.get("cpu_after")
    if before is None or after is None:
        return []
    keys = ("nr_periods", "nr_throttled", "throttled_usec")
    if any(not isinstance(row, dict) or type(row.get(k)) is not int or row[k] < 0
           for row in (before, after) for k in keys):
        raise ValueError("invalid cgroup counters")
    periods, throttled, micros = (after[k] - before[k] for k in keys)
    if min(periods, throttled, micros) < 0:
        return ["Cgroup counters reset during the run. Throttling is unknown.", ""]
    return [f"The shared cgroup recorded {throttled:,} throttled periods across {periods:,} quota periods "
            f"and {micros:,} µs of throttling during this run, including warmup and other processes.", ""]


def render(root=HERE):
    lines = ["[Method and reproduction](README.md) · [All server medians](summary.csv)", "",
             "# Store GET history", "",
             "Each row covers one run. Read across it to compare throughput at the same load. "
             "Different rows can have different binaries, host contention, warmup and clients. "
             "A dash means the server was absent.", "",
             "| Run and raw data | Clients | Warmup | Measured | Trials | " + " | ".join(ALL) + " |",
             "|---|" + "---:|" * (len(ALL) + 4)]
    details, excluded, summaries = [], [], []
    seen = set()
    for name, record, filename, manifest in records(root):
        if name in seen:
            raise ValueError(f"duplicate run ID {name}")
        seen.add(name)
        path = root / filename
        status = record.get("status", "complete")
        if "sha256" in record and digest(path) != record["sha256"]:
            raise ValueError(f"changed trial file for {name}")
        if status != "complete":
            excluded.append(f"- [{name}]({manifest}) — {status}")
            continue
        if "sha256" not in record:
            raise ValueError(f"missing trial digest for {name}")
        dims = {k: record[k] for k in ("lanes", "trials", "warmup", "requests")}
        data = read(path, record["servers"], **dims)
        # Equal work within a round. Rounded requests/s can conceal a difference.
        throughput_leads = round_leads(data, "wall_ns")
        p99_leads = round_leads(data, "p99_us")
        stats = {server: summary(rows) for server, rows in data.items()}
        rates = [f"{stats[s]['rps']:,}" if s in stats else "–" for s in ALL]
        lines.append(f"| [{name}]({filename}) | {dims['lanes']} | {dims['warmup']:,} | "
                     f"{dims['requests']:,} | {dims['trials']} | "
                     + " | ".join(rates) + " |")
        commit = record["source"] or record["recorded"]
        commit = SOURCE_LINKS.get(commit, commit)
        role = "Source" if record["source"] else "Recorded in"
        details += [f"## {name}", "",
                    f"{role} [{commit[:7]}](https://github.com/davidfowl/wirelab/commit/{commit}) · "
                    f"[Metadata]({manifest}) · [Trials]({filename}) · {dims['requests']:,} measured GETs per trial", "",
                    "| Server | Median req/s | Range | CPU µs/GET | Peak MiB | p50 µs | p99 µs | Throughput leads | p99 leads |",
                    "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for server, values in sorted(stats.items(), key=lambda item: -item[1]["rps"]):
            summaries.append(dict(run=name, source=record["source"], recorded=record.get("recorded"),
                                  server=server, **dims, **values, throughput_leads=throughput_leads[server],
                                  p99_leads=p99_leads[server]))
            details.append(f"| {server} | {values['rps']:,} | {values['min_rps']:,}–{values['max_rps']:,} | "
                           f"{values['cpu_us']:.1f} | {values['peak_kib']/1024:.2f} | "
                           f"{values['p50_us']:,.1f} | {values['p99_us']:,.1f} | "
                           f"{throughput_leads[server]}/{dims['trials']} | {p99_leads[server]}/{dims['trials']} |")
        details.append("")
        details.extend(quota_note(record.get("host", {})))
    lines += ["", "Values are median validated requests per second. Warmup and measured counts are totals "
              "across clients per server trial. Each latency column below is a median of trial percentiles.", "",
              "A lead counts a round with the shortest elapsed time for equal work or the lowest recorded p99. "
              "Tied servers each get credit. Servers run separately in rotating order. "
              "These counts describe variation within one run.", ""]
    if excluded:
        lines += ["## Excluded attempts", "", *excluded, ""]
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=list(summaries[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(summaries)
    return {"RESULTS.md": "\n".join(lines + details), "summary.csv": output.getvalue()}


def check_pair(one, four):
    """Check comparable inputs. Contention can still differ during each run."""
    for lanes, record in ((1, one), (4, four)):
        if record.get("status") != "complete" or record["lanes"] != lanes:
            raise ValueError(f"expected a complete {lanes}-client capture")
    for key in ("source", "binaries", "servers", "warmup", "requests", "trials"):
        if one[key] != four[key]:
            raise ValueError(f"different {key} across loads")
    # Only the observed counters should vary in the host descriptor.
    def settings(record):
        return {k: v for k, v in record["host"].items() if k not in ("cpu_before", "cpu_after")}

    if settings(one) != settings(four):
        raise ValueError("different host settings across loads")


def check_base(base):
    # Deliberately exclude generated tables. A new run may only add files.
    ref = text("git", "rev-parse", "--verify", "--end-of-options", base + "^{commit}")
    changed = text("git", "diff", "--name-only", "--no-renames", "--diff-filter=DMT",
                   ref, "--", "bench/history/runs", "bench/history/legacy.json")
    if changed:
        raise ValueError("previous observations changed or disappeared\n" + changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="refresh the two derived views")
    parser.add_argument("--base", help="reject edits or deletion of raw history since this Git revision")
    parser.add_argument("--pair", nargs=2, metavar=("ONE", "FOUR"),
                        help="require matching inputs for two capture IDs at one and four clients")
    args = parser.parse_args()
    if args.base:
        check_base(args.base)
    views = render()
    if args.pair:
        captures = {name: row for name, row, _, _ in records(HERE) if "binaries" in row}
        if not all(name in captures for name in args.pair):
            parser.error("use two capture IDs with build manifests")
        check_pair(*(captures[name] for name in args.pair))
    for filename, data in views.items():
        path = HERE / filename
        if args.write:
            path.write_text(data)
        elif not path.exists() or path.read_text() != data:
            raise SystemExit(f"{path.name} is stale. Run python -m bench.history.report --write")


if __name__ == "__main__":
    main()
