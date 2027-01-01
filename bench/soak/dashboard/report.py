"""Render the GitHub dashboard from immutable, per-attempt JSON records."""
import csv
import json
from pathlib import Path

from . import chart, controls, fast
from .record import LANES, PERIODS, REPO

BASE = f"https://github.com/{REPO}"
HOME = BASE + "/tree/soak-history"
METRICS = ("served", "rate", "errors", "p99", "slowest", "peak", "ceiling", "growth",
           "active_ns", "server_cpu_ns", "client_cpu_ns", "steady_min")
WINDOW = 30


def link(item):
    return f'{BASE}/actions/runs/{item["run"]}/attempts/{item["attempt"]}'


def stem(item):
    return f'{item["run"]}-{item["attempt"]}'


def verdict(lane):
    detail = ", ".join(lane["reasons"])
    return f'**{lane["status"].upper()}**' + (f" · {detail}" if detail else "")


def early_growth(quiet):
    first, second, third = quiet[:3]
    high = max(second, third)
    # Compare integer KiB before rounding. A one-KiB excess can display as +10.00%.
    return first, high, 100 * (high - first) / first, 10 * high > 11 * first


def quiet_cells(lane):
    rows = lane["rows"]
    quiet = [r.get("quiet_kib") for r in rows[:3]]
    if (lane["status"] not in ("pass", "fail") or not lane["metrics"] or len(rows) != PERIODS
            or any(row.get("period") != i for i, row in enumerate(rows))
            or any(type(value) is not int or value <= 0 for value in quiet)):
        return "Unavailable | — | — | — | —"
    first, high, change, excess = early_growth(quiet)
    flag = "**Yes**" if excess else "No"
    return f'{first:,} | {high:,} | {change:+.2f}% | {flag} | {lane["metrics"]["growth"]:+.2f}%'


def quiet_table(items):
    lines = ["| Attempt | Server | First (KiB) | Max 2–3 (KiB) | Early growth | Early >10% | Half-to-half |",
             "|---|---|---:|---:|---:|---|---:|"]
    for item in items:
        for key, name in LANES.items():
            cells = quiet_cells(item["lanes"][key])
            lines.append(f'| [{stem(item)}]({link(item)}) | {name} | {cells} |')
    return lines + [""]


def resource_table(item):
    lines = ["### Active time and client progress", "",
             "| Server | Elapsed | Server CPU | Driver CPU | Fewest replies per steady client in any period |",
             "|---|---:|---:|---:|---:|"]
    for key, name in LANES.items():
        metrics = item["lanes"][key]["metrics"]
        if not metrics or "active_ns" not in metrics:
            lines.append(f"| {name} | — | — | — | — |")
            continue
        clocks = " | ".join(f"{metrics[k] / 1e9:.2f} s" for k in ("active_ns", "server_cpu_ns", "client_cpu_ns"))
        fewest = metrics["steady_min"] if metrics["steady_min"] is not None else "Incomplete count"
        lines.append(f"| {name} | {clocks} | {fewest} |")
    return lines + ["", "Times include outstanding work and exclude recovery pauses. "
                    "CPU sums all threads in each process. Steady clients may reconnect. "
                    "Earlier attempts lack these measurements.", ""]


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
                         "errors", "worst_p99_ms", "slowest_ms", "peak_mib", "ceiling_mib", "growth_pct",
                         "active_ns", "server_cpu_ns", "client_cpu_ns", "steady_min"])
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


def controls_panel(items):
    lines = ["## Controls", ""]
    if not items:
        return lines + ["No completed run of the controls recorded.", ""]
    latest = items[-1]
    passed = next((i for i in reversed(items) if i["conclusion"] == "success"), None)
    lines += [f'[Latest attempt]({link(latest)}) · {latest["started"]} · '
              f'[`{latest["sha"][:8]}`]({BASE}/commit/{latest["sha"]}) · workflow **{latest["conclusion"]}** · '
              + (f'last pass [`{passed["sha"][:8]}`]({link(passed)}), {passed["started"][:10]}' if passed else "no pass recorded"),
              "", "| Part | Result | Time |", "|---|---|---:|"]
    for name, part in latest["parts"].items():
        shown = f'[{name}]({BASE}/actions/runs/{latest["run"]}/job/{part["job"]})' if part["job"] else name
        elapsed = f'{part["seconds"] / 60:.0f} min' if part["seconds"] is not None else "—"
        lines.append(f'| {shown} | **{part["status"].upper()}** | {elapsed} |')
    return lines + ["", "Each control breaks a server on purpose and expects a test to notice. The run page names what "
                    "failed and what it left out. Controls of the native Rattle build are among those left out.", ""]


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
        f'[Last hosted soak]({link(latest)}) · {latest["started"]} · {latest["event"]} · '
        f'[`{latest["sha"][:8]}`]({BASE}/commit/{latest["sha"]}) · attempt {latest["attempt"]} · '
        f'workflow **{latest["conclusion"]}**', "",
        f"[Dashboard]({HOME}) · [Soak history]({BASE}/blob/soak-history/history.csv) · "
        f"[Azure workloads]({BASE}/tree/main/scripts/azure) · "
        f"[Recording status]({BASE}/actions/workflows/soak-dashboard.yml) · "
        f"[Limits and method]({BASE}/tree/main/bench/soak)", "",
        "## Historical hosted recovery check", "",
        "| Server | Soak | Periods | Checked replies | Errors | Worst p99 | Slowest GET | Peak / limit | Quiet RSS growth |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, name in LANES.items():
        lane = latest["lanes"][key]
        m = lane["metrics"]
        detail = (f'{m["served"]:,} | {m["errors"]} | {m["p99"]:.2f} ms | {m["slowest"]:.2f} ms | '
                  f'{m["peak"]:.1f} / {m["ceiling"]:.1f} MiB | {m["growth"]:+.2f}%'
                  if m else "— | — | — | — | — | —")
        if lane["job"]:
            name = f'[{name}]({BASE}/actions/runs/{latest["run"]}/job/{lane["job"]})'
        header.append(f'| {name} | {verdict(lane)} | {len(lane["rows"])}/20 | {detail} |')
    header += [f"| Native Rattle | [Separate runs]({BASE}/tree/main/bench/soak/rattle) | — | — | — | — | — | — | — |", "",
               "Each job runs 20 × 30 s on loopback. Checked replies count successful requests, "
               "excluding refusals and interrupted attempts. A pass requires all checks including shutdown. "
               "Wrong replies, any unrecovered request credit, a small GET over 2 s or quiet RSS growth "
               "above 10% fail the check. Missing evidence cannot pass.", ""]
    header += resource_table(latest)
    header += ["### Quiet memory after traffic", "",
               "Early growth compares the first reading with the higher of periods 2 and 3. "
               "The flag uses exact KiB. Only the comparison of the two half-run maxima "
               "counts toward the job’s growth verdict.", ""]
    header += quiet_table([latest])
    header += fast_panel(fast.history(folder))
    header += controls_panel(controls.history(folder))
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
    if len(items) > 1:
        lines += ["", "<details><summary>Quiet memory for previous attempts in this table</summary>", ""]
        lines += quiet_table(reversed(items[-WINDOW:-1]))
        lines += ["</details>"]
    (folder / "README.md").write_text("\n".join(lines) + "\n")
    return "\n".join(header)
