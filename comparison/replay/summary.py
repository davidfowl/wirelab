"""Count the verdicts of a replayed suite and check that our servers gave the same answer.

    python comparison/replay/summary.py kestrel llhttp h11
    python comparison/replay/summary.py --differ kestrel
    python comparison/replay/summary.py --reasons kestrel llhttp h11

It reads <suite>/results/{csharp,blood,rattle}.json. It starts nothing.
For each case it compares, across the three servers, every status code, the
number of replies and whether the connection was closed. Reason phrases are free
text and may differ. The exit status is 1
when a result file is missing or the servers differ on any case. With --reasons a
difference that reasons.json explains is allowed.
--differ also lists each case whose verdict is not agree, grouped by what
differs, which is the starting point for sorting the differences.
--reasons reads <suite>/reasons.json, which names every differing case under one
reason, and prints the tables of RESULTS.md. The exit status is 1 when a
differing case has no reason or two, or a reason names a case that agrees.
"""
import argparse
import collections
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SERVERS = ("csharp", "blood", "rattle")
SORTS = {"gap": "Gaps", "rule": "Differences we keep", "test": "Differences that come from the test",
         "servers": "Differences between our servers"}


def answer(result):
    ours = result["ours"]
    codes = [line.split(" ")[1] for line in ours["lines"]]
    return codes, ours["served"], ours["closes"]


def reasons(suites, unequal):
    """Check that each differing case has exactly one reason, and print the counts by reason.

    unequal holds, for each suite, the cases our servers answer differently. They need a reason of their own."""
    bad = 0
    table = {}
    for suite in suites:
        results = json.loads((HERE / suite / "results" / f"{SERVERS[0]}.json").read_text())["results"]
        differ = {result["name"] for result in results if result["verdict"] == "differ"}
        seen = collections.Counter()
        for entry in json.loads((HERE / suite / "reasons.json").read_text()):
            if entry["sort"] not in SORTS:
                raise SystemExit(f"{suite}: unknown sort {entry['sort']!r}")
            if entry["sort"] == "servers":
                explained = unequal[suite] & set(entry["cases"])
                unequal[suite] -= explained
                for name in sorted(set(entry["cases"]) - explained):
                    print(f"{suite}: our servers agree on {name}", file=sys.stderr)
                    bad += 1
            else:
                seen.update(entry["cases"])
            table.setdefault((entry["sort"], entry["what"], entry["why"]), {})[suite] = len(entry["cases"])
        for name in sorted(unequal[suite]):
            print(f"{suite}: our servers differ on {name}, and no reason says why", file=sys.stderr)
            bad += 1
        for name in sorted(differ - seen.keys()):
            print(f"{suite}: no reason for {name}", file=sys.stderr)
            bad += 1
        for name in sorted(seen):
            if name not in differ or seen[name] > 1:
                print(f"{suite}: {name} {'has two reasons' if name in differ else 'does not differ'}", file=sys.stderr)
                bad += 1
    for sort, title in SORTS.items():
        rows = [(what, why, counts) for (kind, what, why), counts in table.items() if kind == sort]
        print(f"\n{title}: {sum(sum(counts.values()) for _, _, counts in rows)}\n\n| What | Cases | Why |\n|---|---:|---|")
        for what, why, counts in rows:
            print(f"| {what}. | {', '.join(f'{count} {suite}' for suite, count in counts.items())} | {why} |")
    return bad


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("suites", nargs="+")
    parser.add_argument("--differ", action="store_true", help="list the cases that do not agree")
    parser.add_argument("--reasons", action="store_true", help="check the sorting and print the tables by reason")
    args = parser.parse_args()
    bad = 0
    print("| Suite | Cases | Agree | Differ | Not comparable | Same answer from C#, Blood and Rattle |")
    print("|---|---:|---:|---:|---:|---|")
    listing = []
    unequal = {suite: set() for suite in args.suites}
    for suite in args.suites:
        reports = {}
        for server in SERVERS:
            path = HERE / suite / "results" / f"{server}.json"
            if not path.exists():
                print(f"{suite}: no results for {server}", file=sys.stderr)
                bad += 1
                continue
            reports[server] = json.loads(path.read_text())
        if len(reports) != len(SERVERS):
            continue
        rows = [reports[server]["results"] for server in SERVERS]
        if len({len(results) for results in rows}) != 1:
            print(f"{suite}: the result files hold different numbers of cases", file=sys.stderr)
            bad += 1
            continue
        same = 0
        totals = collections.Counter()
        for trio in zip(*rows):
            name = trio[0]["name"]
            if len({result["name"] for result in trio}) != 1:
                raise SystemExit(f"{suite}: the result files are not in the same order at {name}")
            answers = [answer(result) for result in trio]
            verdicts = {result["verdict"] for result in trio}
            exited = [server for server, result in zip(SERVERS, trio) if "serverExited" in result]
            if answers[0] == answers[1] == answers[2] and len(verdicts) == 1 and not exited:
                same += 1
            else:
                unequal[suite].add(name)
                listing.append(f"SERVERS DIFFER {suite}: {name}")
                for server, result in zip(SERVERS, trio):
                    ours = result["ours"]
                    listing.append(f"    {server}: {'; '.join(ours['lines']) or 'no reply'}, "
                                   f"{'closed' if ours['closes'] else 'open'}"
                                   + (f", {ours['error']}" if ours.get("error") else "")
                                   + (f", server exited {result['serverExited']}" if "serverExited" in result else ""))
            totals[trio[0]["verdict"]] += 1
            if args.differ and trio[0]["verdict"] != "agree":
                first = trio[0]
                what = "; ".join(f"{field}: {json.dumps(value['upstream'])} vs {json.dumps(value['ours'])}"
                                 for field, value in first["fields"].items() if value["verdict"] == "differ")
                listing.append(f"{first['verdict']} {suite}: {name} :: {what or 'nothing comparable'} :: "
                               f"{'; '.join(first['ours']['lines']) or 'no reply'}, "
                               f"{'closed' if first['ours']['closes'] else 'open'}")
        count = len(rows[0])
        print(f"| {suite} | {count} | {totals['agree']} | {totals['differ']} | {totals['unknown']} | "
              f"{same} of {count} |")
    for line in listing:
        print(line)
    if args.reasons:
        bad += reasons(args.suites, unequal)
    else:
        bad += sum(map(len, unequal.values()))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
