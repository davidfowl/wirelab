"""Render the GitHub dashboard from immutable, per-attempt JSON records."""
import csv
import json
from pathlib import Path

from . import chart, fast
from .record import LANES, REPO

BASE = f"https://github.com/{REPO}"
HOME = BASE + "/tree/soak-history"
METRICS = ("served", "rate", "errors", "p99", "slowest", "peak", "ceiling", "growth")
WINDOW = 30


def link(item):
    return f'{BASE}/actions/runs/{item["run"]}/attempts/{item["attempt"]}'


def stem(item):
    return f'{item["run"]}-{item["attempt"]}'


def verdict(lane):
    detail = ", ".join(lane["reasons"])
    return f'**{lane["status"].upper()}**' + (f" · {detail}" if detail else "")


def movement(series):
    current = series[-1]
    if current["status"] == "incomplete":
        return "Missing evidence"
    if current["status"] == "fail":
        return "Regression" if any(i["status"] == "pass" for i in series[:-1]) else "Investigate"
    previous = next((i for i in reversed(series[:-1]) if i["status"] == "pass"), None)
    if not previous:
        return "First pass"
    changes = []
    for field, unit in (("rate", "/s"), ("p99", " ms"), ("peak", " MiB"), ("growth", " pp")):
        delta = current["metrics"][field] - previous["metrics"][field]
        changes.append(f"{delta:+,.2f}{unit}")
    return f'[vs {stem(previous)}]({link(previous)}) · ' + " / ".join(changes)


def export(folder, items):
    with (folder / "history.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["started_utc", "run", "attempt", "event", "sha", "profile", "server",
                         "job", "traffic", "status", "reasons", "periods", "served", "served_per_busy_s",
                         "errors", "worst_p99_ms", "slowest_ms", "peak_mib", "ceiling_mib", "growth_pct"])
        for i in items:
            for key, name in LANES.items():
                lane = i["lanes"][key]
                metrics = lane["metrics"] or {}
                writer.writerow([i["started"], i["run"], i["attempt"], i["event"], i["sha"], i["profile"],
                                 name, lane["conclusion"], lane["traffic"], lane["status"],
                                 ", ".join(lane["reasons"]), len(lane["rows"]), *(metrics.get(k) for k in METRICS)])


def fast_panel(items):
    lines = ["## Fast checks", ""]
    if not items:
        return lines + ["No completed fast runs recorded.", ""]
    latest = items[-1]
    seconds = latest["seconds"]
    elapsed = f"{seconds} s" if seconds is not None else "unknown duration"
    lines += [
        f'[Latest attempt]({link(latest)}) · {latest["started"]} · '
        f'[`{latest["sha"][:8]}`]({BASE}/commit/{latest["sha"]}) · '
        f'workflow **{latest["conclusion"]}** · job {elapsed}', "",
        "| Check | Latest attempt | Step time | Last pass or failure · run start | Tested revision |",
        "|---|---|---:|---|---|",
    ]
    for key, (label, _) in fast.STEPS.items():
        check = latest["checks"][key]
        elapsed = f'{check["seconds"]} s' if check["seconds"] is not None else "—"
        previous = next((i for i in reversed(items)
                         if i["checks"][key]["status"] in ("success", "failure")), None)
        evidence = "— | —"
        if previous:
            status = previous["checks"][key]["status"].upper()
            evidence = (f'[{status}]({link(previous)}) · {previous["started"][:16].replace("T", " ")} UTC | '
                        f'[`{previous["sha"][:8]}`]({BASE}/commit/{previous["sha"]})')
        lines.append(f'| {label} | **{check["status"].upper()}** | {elapsed} | {evidence} |')
    return lines + ["", f"[All fast results]({BASE}/blob/soak-history/checks.csv) · "
                    f"[Workflow runs]({BASE}/actions/workflows/{fast.WORKFLOW}) · "
                    f"[Scope]({BASE}/blob/main/docs/guide.md#fast-checks-on-main)", "",
                    "Skipped and missing checks provide no new evidence. The Rattle check uses rustc only. "
                    "Lean and TLC check shared models. None of these checks grants release approval.", ""]


def build(folder):
    items = sorted((json.loads(p.read_text()) for p in (folder / "runs").glob("*.json")),
                   key=lambda i: (i["started"], i["run"], i["attempt"]))
    if not items:
        raise ValueError("no completed attempts")
    export(folder, items)
    latest = items[-1]
    matching = [i for i in items if i["profile"] == latest["profile"]]
    series = {key: [dict(run=i["run"], attempt=i["attempt"], **i["lanes"][key]) for i in matching]
              for key in LANES}
    header = [
        "# WireLab · HTTP/1.1 server health", "",
        f'[Latest soak]({link(latest)}) · {latest["started"]} · {latest["event"]} · '
        f'[`{latest["sha"][:8]}`]({BASE}/commit/{latest["sha"]}) · attempt {latest["attempt"]} · '
        f'workflow **{latest["conclusion"]}**', "",
        f"[Dashboard]({HOME}) · [Soak history]({BASE}/blob/soak-history/history.csv) · "
        f"[Soak runs]({BASE}/actions/workflows/nightly-soak.yml) · "
        f"[Recording status]({BASE}/actions/workflows/soak-dashboard.yml) · "
        f"[Limits and method]({BASE}/tree/main/bench/soak)", "",
        "## Latest recovery check", "",
        "| Server | Soak | Periods | Errors | Worst p99 | Slowest GET | Peak / limit | Quiet RSS growth |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for key, name in LANES.items():
        lane = latest["lanes"][key]
        m = lane["metrics"]
        detail = (f'{m["errors"]} | {m["p99"]:.2f} ms | {m["slowest"]:.2f} ms | '
                  f'{m["peak"]:.1f} / {m["ceiling"]:.1f} MiB | {m["growth"]:+.2f}%'
                  if m else "— | — | — | — | —")
        if lane["job"]:
            name = f'[{name}]({BASE}/actions/runs/{latest["run"]}/job/{lane["job"]})'
        header.append(f'| {name} | {verdict(lane)} | {len(lane["rows"])}/20 | {detail} |')
    header += [f"| Native Rattle | [Local runs only]({BASE}/tree/main/bench/soak/rattle) | — | — | — | — | — | — |", "",
               "Each job runs 20 × 30 s on loopback. A pass requires all checks including shutdown. "
               "Wrong replies, any unrecovered request credit, a small GET over 2 s or quiet RSS growth "
               "above 10% fail the check. Missing evidence cannot pass.", ""]
    header += fast_panel(fast.history(folder))
    lines = header + [Path(__file__).with_name("gates.md").read_text().strip(), "",
                      "## Changes over time", "",
                      "Up to 30 attempts with the latest workload profile, oldest first. Each chart uses its own scales. "
                      "Rate uses 600 planned traffic seconds. Latency is the highest per-period p99 for "
                      "small GETs. Growth compares the maximum quiet RSS in each half.", "",
                      "Changes since the previous pass use chart order (rate, p99, peak, growth in percentage "
                      "points). A failed check following a pass flags a regression for investigation. "
                      "Chart deltas do not grade attempts.", ""]
    for key, name in LANES.items():
        rows = series[key]
        (folder / f"{key}.svg").write_text(chart.render(rows[-WINDOW:]))
        last = rows[-1]["metrics"]
        summary = movement(rows)
        if last and rows[-1]["status"] != "incomplete":
            summary = f'**{last["served"]:,} served** · {summary}'
        lines += [f"### {name}", "", summary, "",
                  f"![{name} recovery trends]({key}.svg)", ""]
    lines += ["## Recent soak attempts", "",
              f"[Download full history]({BASE}/raw/refs/heads/soak-history/history.csv) · "
              "[All numeric samples](runs/)", "",
              "| Started (UTC) | Revision | Attempt | C# | Blood | Data |", "|---|---|---|---|---|---|"]
    for i in reversed(items[-WINDOW:]):
        statuses = " | ".join(verdict(i["lanes"][key]) for key in LANES)
        lines.append(f'| {i["started"][:16].replace("T", " ")} | [`{i["sha"][:8]}`]({BASE}/commit/{i["sha"]}) '
                     f'| [{stem(i)}]({link(i)}) | {statuses} | [JSON](runs/{stem(i)}.json) |')
    (folder / "README.md").write_text("\n".join(lines) + "\n")
    return "\n".join(header)
