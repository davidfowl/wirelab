"""Run the checks in evidence/ that verify.sh runs and that need no native Rattle compiler.

    python3 -B -m scripts.ci.controls --part 1/4
    python3 -B -m scripts.ci.controls --list

The list comes from verify.sh, so a check added there runs here too. Every check runs even
after one fails. Rattle builds use rustc here and carry no native verdict."""
import argparse
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
LINE = re.compile(r"\s*python3?(?: -[uB])* (evidence/[\w-]+\.py.*)")
BUILD = re.compile(r"\s*(dotnet build .*|\(cd [\w/-]+ && .*blood build.*\))")
LIMIT = 1800
# Why a check cannot run without the native compiler or another tool the job lacks.
SKIPPED = {}
# Seconds on four CPUs, for the checks over a minute. Only the split between jobs uses them.
SLOW = {}


def commands(plan):
    """Each check in verify.sh, once, with the mode that uses rustc."""
    found = []
    for line in plan.splitlines():
        if match := LINE.fullmatch(line):
            words = shlex.split(match[1].replace('"${1:-native}"', "compat"))
            if words not in found:
                found.append(words)
    return found


def builds(plan):
    """The C# and Blood builds in verify.sh, which some checks expect to find."""
    return list(dict.fromkeys(match[1] for line in plan.splitlines() if (match := BUILD.fullmatch(line))))


def reason(words):
    return SKIPPED.get(" ".join(words)) or SKIPPED.get(words[0])


def split(checks, parts):
    """Give each check to the part with the least work, longest first."""
    jobs = [[] for _ in range(parts)]
    load = [0] * parts
    for words in sorted(checks, key=lambda words: (-SLOW.get(" ".join(words), 10), words)):
        least = load.index(min(load))
        jobs[least].append(words)
        load[least] += SLOW.get(" ".join(words), 10)
    return jobs


def run(words, log):
    """Its exit status, or None when it outlasts the limit. Its children stop with it."""
    started = time.monotonic()
    with open(log, "wb") as output:
        child = subprocess.Popen([sys.executable, "-B", "-u", *words], cwd=ROOT, stdin=subprocess.DEVNULL,
                                 stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            status = child.wait(LIMIT)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            status = None
    return status, time.monotonic() - started


def report(lines):
    print("\n".join(lines), flush=True)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a") as summary:
            print("\n".join(lines), file=summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--part", default="1/1", help="which share to run, as 2/4")
    parser.add_argument("--build", action="store_true", help="first make the builds the checks expect")
    parser.add_argument("--list", action="store_true", help="show the shares and the skipped checks")
    parser.add_argument("--logs", type=Path, default=ROOT.parent / "scratch/controls")
    args = parser.parse_args()
    part, parts = map(int, args.part.split("/"))
    if not 1 <= part <= parts:
        parser.error("choose a part such as 2/4")
    plan = (ROOT / "verify.sh").read_text()
    checks = commands(plan)
    jobs = split([words for words in checks if not reason(words)], parts)
    skipped = [f"- `{' '.join(words)}`: {reason(words)}" for words in checks if reason(words)]
    if args.list:
        for number, job in enumerate(jobs, 1):
            print(f"part {number}:", *(" ".join(words) for words in job), sep="\n  ")
        print("skipped:", *skipped, sep="\n")
        return
    args.logs.mkdir(parents=True, exist_ok=True)
    if args.build:
        for command in builds(plan):
            print("building", command, flush=True)
            subprocess.run(["bash", "-e", "-c", command], cwd=ROOT, check=True, stdin=subprocess.DEVNULL, timeout=LIMIT)
    failed = []
    for words in jobs[part - 1]:
        name = " ".join(words)
        log = args.logs / (re.sub(r"[^\w.-]+", "_", name) + ".log")
        status, seconds = run(words, log)
        verdict = "passed" if status == 0 else f"over {LIMIT} s" if status is None else f"FAILED ({status})"
        print(f"{verdict} {seconds:.0f}s {name}", flush=True)
        if status != 0:
            failed.append(f"- `{name}`: {verdict}")
            print("\n".join("    " + line for line in log.read_text(errors="replace").splitlines()[-25:]), flush=True)
    report([f"## Controls, part {part} of {parts}", "",
            f"{len(jobs[part - 1]) - len(failed)} of {len(jobs[part - 1])} passed.", *failed])
    if part == 1:
        report(["", "Not run, and why:", "", *skipped])
    raise SystemExit(bool(failed))


if __name__ == "__main__":
    main()
