"""Run each CVE record's regressions against C#, Blood and Rattle and write CVE-MATRIX.md.

Each test runs once per implementation, one at a time. --check runs nothing. It
fails when the committed table no longer matches which tests cover which servers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
TABLE = ROOT / "CVE-MATRIX.md"
NAMES = {"csharp": "C#", "blood": "Blood", "rattle": "Rattle"}
MODEL = "tla/check-pool.py"
PORT = "18093"

# Records about a client or a proxy have no server path. The key is the index's related_property.
OTHER_ROLE = {
    "interim-limit": "client rule about interim replies",
    "early-final": "client rule about a final reply before the upload",
    "front-body": "proxy rule, we have no proxy",
    "back-body": "proxy rule, we have no proxy and our client has no pool",
    "advertisement": "client rule about a switch on a 200",
    "unsolicited": "client rule about an unasked 101",
}
# Public library tests for a rule, beyond those the index names. A "conformance:" entry
# is one case of the expect profile run against each public client example.
LIBRARY = {
    "interim-limit": ["conformance:expect.no-budget"],
    "early-final": ["conformance:expect.early-ok"],
    **dict.fromkeys(("line", "pending-cr", "payload", "fold", "trailers", "chain", "duplicates", "drain"),
                    ["tests/library/cve_public.py"]),
}
# Records the index gives no rule. The pinned Kestrel source and its tests supplied
# one for each (#74). The test file says how sure each attribution is.
BY_RECORD = {
    "CVE-2025-55315": ["tests/library/cve_public.py"],
    "CVE-2026-88092": ["tests/library/cve_public.py"],
}
# Server rules the public servers cannot show. The fixture test stays the only one.
NO_PUBLIC = dict.fromkeys(
    ("range-quota", "range-number"),
    "the public servers serve no ranges. They hand Range to the handler, and the hello examples ignore it "
    "([cve_public](../tests/library/cve_public.py) checks that)")
# Public server tests that also cover records from the wider lists in evidence/cves.
PUBLIC = ["tests/library/framing_edges.py", "tests/library/deadlines.py",
          "tests/library/teardown.py", "tests/library/idle_slots.py"]

# Keep one implementation in the shared fixture lists, then run the module as usual.
ONE_FIXTURE = """
import runpy, sys
from tests import direct_checks
from tests.client import responses, upload_checks
for rows in (direct_checks.DIRECT, responses.DIRECT_CLIENTS, upload_checks.CLIENTS):
    rows[:] = [rows[int(sys.argv[2])]]
runpy.run_module(sys.argv[1], run_name="__main__")
"""


def kind(test):
    """Which binary a test starts: the protocol fixture, the public library or a model."""
    if test == MODEL:
        return "model"
    if test.startswith("conformance:"):
        return "library"
    text = (PROJECT / test).read_text()
    if "EXAMPLES" in text:
        return "library"
    if re.search(r"\b(DIRECT|DIRECT_CLIENTS|CLIENTS)\b", text):
        return "fixture"
    raise ValueError(test + " names no known server list")


def plan():
    """Return the tracked rows, the wider rows and every (test, implementation) to run."""
    records = json.loads((ROOT / "case-index.json").read_text())["records"]
    tracked = {}
    for uid, row in sorted(records.items()):
        rule = row["related_property"]
        tests = [row["regression"]] if row["regression"] else []
        tests += [t for t in (row.get("library_regression"),
                              (row["component_proof"] or {}).get("library_regression")) if t]
        tests += LIBRARY.get(rule, []) + BY_RECORD.get(uid, [])
        tracked[uid] = dict(source=row["source_markdown"], tests=tests, unshown=NO_PUBLIC.get(rule),
                            reason=OTHER_ROLE.get(rule) or (None if tests else "the index names no rule or test"))
    wider = {}
    lists = "\n".join(p.read_text() for p in sorted((ROOT / "cves").glob("*.md")))
    for test in PUBLIC:
        named = set(re.findall(r"CVE-\d+-\d+", (PROJECT / test).read_text()))
        named |= {re.search(r"CVE-\d+-\d+", line)[0] for line in lists.splitlines()
                  if line.startswith("| [CVE-") and f"({'../../' + test})" in line}
        for uid in named - set(tracked):
            wider.setdefault(uid, []).append(test)
    runs = sorted({(t, "all" if kind(t) == "model" else impl)
                   for tests in [*(r["tests"] for r in tracked.values()), *wider.values()]
                   for t in tests for impl in NAMES})
    return tracked, dict(sorted(wider.items())), [f"{t} {impl}" for t, impl in runs]


def command(test, impl, rattle):
    if test == MODEL:
        return [sys.executable, "-u", test]
    if test.startswith("conformance:"):
        manifest = json.loads((PROJECT / "conformance/project.json").read_text())
        candidate = manifest["candidates"][list(NAMES).index(impl)]
        client = next(a["command"] for a in candidate["adapters"] if "expect" in a["profiles"])
        client = [rattle["client"] if impl == "rattle" and "rattle" in part else part.replace("{port}", PORT)
                  for part in client]
        return [sys.executable, "conformance/run.py", "--case", test.split(":")[1], "expect", "--", *client]
    module = test[:-3].replace("/", ".")
    if kind(test) == "library":
        return [sys.executable, "-u", "-m", module, impl]
    return [sys.executable, "-u", "-c", ONE_FIXTURE, module, str(list(NAMES).index(impl))]


def execute(runs, rattle):
    env = dict(os.environ, RATTLE_EXE=rattle["fixture"], RATTLE_EXAMPLE=rattle["library"])
    results, failures = {}, {}
    for run in runs:
        test, impl = run.split()
        args = command(test, impl, rattle)
        print("RUN", run, flush=True)
        try:
            done = subprocess.run(args, cwd=PROJECT, env=env, timeout=1200, text=True, errors="replace",
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            ok, output = done.returncode == 0, done.stdout
        except subprocess.TimeoutExpired as late:
            ok, output = False, (late.stdout or "") + "\nno result after 1200 s"
        results[run] = "passed" if ok else "failed"
        if not ok:
            shown = " ".join("<inline program>" if a == ONE_FIXTURE else a for a in args)
            failures[run] = dict(command=shown, output=output.strip().splitlines()[-12:])
        print(results[run].upper(), run, flush=True)
    return results, failures


def link(test):
    if test.startswith("conformance:"):
        return f"[{test.split(':')[1]}](../conformance/cases.json)"
    return f"[{Path(test).stem}](../{test})"


def cell(tests, impl, reason, results, unshown=None):
    """Return the text of one cell and the group it counts in."""
    parts, kinds, states = [], set(), set()
    for test in tests:
        where = kind(test)
        state = results[f"{test} {'all' if where == 'model' else impl}"]
        kinds.add(where)
        states.add(state)
        parts.append(f"{state} ({where}: {link(test)})")
    failed = "failed" in states
    if reason:
        text = "n/a: " + reason + (". Our own " + ("model" if kinds == {"model"} else "client") + ": "
                                   + " · ".join(parts) if parts else "")
        return text, "failed" if failed else "n/a"
    if "library" not in kinds:
        text = " · ".join(parts).replace("(fixture:", "(fixture only:")
        return text + (". No public test: " + unshown if unshown else ""), "failed" if failed else "fixture only"
    return " · ".join(parts), "failed" if failed else "passed"


def render(tracked, wider, meta, results, failures):
    head = "| CVE | " + " | ".join(NAMES.values()) + " |"
    rows, gaps, count = [], [], dict.fromkeys(("passed", "failed", "fixture only", "n/a"), 0)
    unexplained = 0
    for uid, row in tracked.items():
        cells = [cell(row["tests"], impl, row["reason"], results, row["unshown"]) for impl in NAMES]
        for _, group in cells:
            count[group] += 1
        if any(group == "fixture only" for _, group in cells):
            unexplained += sum(group == "fixture only" for _, group in cells) if not row["unshown"] else 0
            gaps.append(f"- **{uid}** {', '.join(link(t) for t in row['tests'])}"
                        + (". Reason: " + row["unshown"] if row["unshown"] else ". No reason recorded."))
        rows.append(f"| {row['source']} | " + " | ".join(text for text, _ in cells) + " |")
    extra = [f"| [{uid}](https://www.cve.org/CVERecord?id={uid}) | "
             + " | ".join(cell(tests, impl, None, results)[0] for impl in NAMES) + " |"
             for uid, tests in wider.items()]
    lines = [
        "# Which server passed each CVE regression?", "",
        "Generated by `python evidence/cve_matrix.py`. Do not edit by hand.", "",
        f"Run on commit `{meta['commit']}`" + (" with uncommitted changes" if meta["dirty"] else "") + ". " + meta["note"],
        "",
        f"Of **{sum(count.values())} cells** for the {len(tracked)} tracked records: **{count['passed']} passed** "
        f"with a public library test, **{count['fixture only']} passed on the fixture only** "
        f"({unexplained} without a reason), "
        f"**{count['failed']} failed** and **{count['n/a']} do not apply**.",
        "",
        "- **fixture** is the protocol test program built from the library source: "
        "`src/csharp` Direct.dll, `src/blood/wire` and the Rattle `wire`.",
        "- **library** is a program that uses only the public API: the hello and client examples "
        "and the adapters under `tests/library`.",
        "- **fixture only** means no public library test is mapped to that record here. "
        "The cell says why when the public servers cannot show the rule.",
        "- **n/a** gives the reason. For a client rule the cell also shows how our own client did.",
        "- A cell is the result of the whole linked test for that server. One test can serve several rows.",
        "- A pass shows a related local rule held in this run. It does not show that we reproduced the original bug.",
        "", head, "| --- | --- | --- | --- |", *rows, "",
        "## Binaries used", "",
        *[f"- {name}: `{path}` sha256 `{digest}`" for name, (path, digest) in sorted(meta["binaries"].items())], "",
        "## Records from the wider lists", "",
        "These records are in [evidence/cves](cves) and not among the tracked records. "
        "Only the public server tests that name them were run.", "",
        head, "| --- | --- | --- | --- |", *extra, "",
        "## Failures", "",
    ]
    for run, item in failures.items():
        lines += [f"`{run}` failed. Command: `{item['command']}`", "", "```", *item["output"], "```", ""]
    if not failures:
        lines += ["None in this run.", ""]
    lines += ["## Records with no public library test", "",
              "These passed on the fixture. No test here sends the same input to the public servers. "
              "A reason says why none can.", "",
              *(gaps or ["None."]), "",
              "## Run it again", "", "```sh", "source env.sh", "python -u evidence/cve_matrix.py",
              "python evidence/cve_matrix.py --check", "```", "",
              "The first command starts servers on fixed ports. Run it alone. Build the C#, Blood and Rattle "
              "programs first, as [verify.sh](../verify.sh) does. `RATTLE_EXE`, `RATTLE_EXAMPLE` and "
              "`RATTLE_CLIENT` choose other Rattle programs.", "",
              "<!-- recorded " + json.dumps(dict(meta=meta, results=results, failures=failures), sort_keys=True) + " -->", ""]
    return "\n".join(lines), count


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare the committed table with the current test map")
    parser.add_argument("--note", default="", help="a sentence about this run for the top of the table")
    args = parser.parse_args()
    os.chdir(PROJECT)
    tracked, wider, runs = plan()
    if args.check:
        text = TABLE.read_text()
        kept = json.loads(re.search(r"<!-- recorded (.*) -->", text)[1])
        if sorted(kept["results"]) != runs:
            changed = sorted(set(kept["results"]) ^ set(runs))
            sys.exit("CVE-MATRIX.md is stale. Run python evidence/cve_matrix.py. Changed: " + ", ".join(changed))
        fresh, count = render(tracked, wider, kept["meta"], kept["results"], kept["failures"])
        if fresh != text:
            sys.exit("CVE-MATRIX.md differs from its recorded run. Run python evidence/cve_matrix.py")
    else:
        if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
            sys.exit("the regressions need Python assertions")
        rattle = {key: os.environ.get(name, "src/rattle/bazel-bin/" + file)
                  for key, name, file in (("fixture", "RATTLE_EXE", "wire"), ("library", "RATTLE_EXAMPLE", "hello"),
                                          ("client", "RATTLE_CLIENT", "client_example"))}
        binaries = {"C# fixture": "src/csharp/bin/Release/net11.0/Direct.dll",
                    "C# library": "examples/csharp/bin/Release/net11.0/Example.dll",
                    "Blood fixture": "src/blood/wire", "Blood library": "examples/blood/hello",
                    **{"Rattle " + key: path for key, path in rattle.items()},
                    "Rattle request body adapter": "src/rattle/bazel-bin/handler_checks"}
        git = lambda *a: subprocess.check_output(["git", *a], text=True).strip()
        meta = dict(commit=git("rev-parse", "HEAD"), dirty=bool(git("status", "--porcelain")), note=args.note,
                    binaries={name: (path, digest(path)) for name, path in binaries.items()})
        results, failures = execute(runs, rattle)
        text, count = render(tracked, wider, meta, results, failures)
        TABLE.write_text(text)
    print(", ".join(f"{n} {group}" for group, n in count.items()), "of", sum(count.values()), "cells.",
          len(runs), "runs recorded.")
    if count["failed"]:
        sys.exit("a regression failed. See the Failures section of evidence/CVE-MATRIX.md")


if __name__ == "__main__":
    main()
