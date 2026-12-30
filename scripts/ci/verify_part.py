"""Write the script that one machine of the whole verification runs.

verify.sh takes longer than the six hours that GitHub gives a job. Most of that
is a long list of `python evidence/check-*.py` commands. Split only standalone
checks, and give each to the machine with the least to do, the longest first.
Every machine needs the programs installed for later commands. A
skipped command keeps its line, so line numbers in the log match verify.sh.

    python3 -B -m scripts.ci.verify_part 1/3 [--keep-going] > part.sh
"""
import argparse
from pathlib import Path
import re

# One command by itself on its line: no pipe, redirection, list or continuation.
SHARED = re.compile(r"( *)(python (?:-B )?(?:-u )?evidence/check-[\w-]+\.py[^|&;<>\\]*)")
STRICT = "set -euo pipefail"
# Seconds of the long checks in run 52798558364. They only decide which machine
# runs what, so a stale number costs time and never a check.
SECONDS = {
    "check-slow-requests.py": 2060,
    "check-client-pool.py": 1590,
    "check-client-reuse.py": 1240,
    "check-proxy-client.py": 940,
    "check-targets.py": 820,
    "check-cve-public.py": 780,
    "check-fuzz-clients.py": 670,
    "check-upload-trailers.py": 640,
    "check-quiet-connections.py": 640,
    "check-client-connect.py": 610,
    "check-rattle-duplex.py": 520,
    "check-soak.py": 500,
    "check-rattle-body-rate.py": 480,
    "check-client-interrupt.py": 430,
    "check-interim.py": 430,
    "check-client-hosts.py": 400,
    "check-client-tls.py": 390,
    "check-framing-edges.py": 320,
    "check-rattle-upgrade.py --close-policy": 310,
    "check-idle-slots.py": 310,
    "check-client-large.py": 300,
    "check-fuzz.py": 290,
    "check-file-replies.py": 250,
    "check-csharp-watch.py": 240,
    "check-client-rules.py": 230,
    "check-rattle-errors.py": 220,
    "check-rattle-read.py": 220,
    'check-range-spans.py "${1:-native}"': 220,
    "check-simulation.py": 200,
    "check-refill.py": 200,
    "check-rattle-read.py --cancel": 200,
    "check-rattle-hints.py": 190,
    "check-blood-body-rate.py": 180,
}
OTHER = 40  # the mean of all the rest


def shared(script):
    """The numbers of the lines that only one machine runs."""
    return [n for n, line in enumerate(script.split("\n"))
            if SHARED.fullmatch(line) and "--install" not in line.split()]


def machines(script, of):
    """The machine, from 0, that runs each shared line."""
    lines = script.split("\n")

    def seconds(n):
        return SECONDS.get(SHARED.fullmatch(lines[n])[2].split("evidence/")[1].strip(), OTHER)

    load, runs = [0] * of, {}
    for n in sorted(shared(script), key=seconds, reverse=True):
        runs[n] = load.index(min(load))
        load[runs[n]] += seconds(n)
    return runs


def part(script, index, of, keep_going=False):
    if not 1 <= index <= of:
        raise ValueError(f"no part {index} of {of}")
    lines = script.split("\n")
    if lines.count(STRICT) != 1:
        raise ValueError(f"expected one line {STRICT!r}")
    for n, machine in machines(script, of).items():
        if machine != index - 1:
            indent, command = SHARED.fullmatch(lines[n]).groups()
            lines[n] = f"{indent}: 'part {machine + 1} runs' {command}"
    if keep_going:
        at = lines.index(STRICT)
        # On one line, so that the numbers stay those of verify.sh.
        lines[at] = ("set -uo pipefail; failures=0; trap 'echo \"FAILED line $LINENO: $BASH_COMMAND\"; "
                     "failures=$((failures + 1))' ERR")
        lines.append('echo "$failures failed"; ((failures == 0))')
    return "\n".join(lines) + ("\n" if keep_going else "")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("part", help="for example 1/3")
    parser.add_argument("--keep-going", action="store_true", help="list every failure instead of stopping at the first")
    args = parser.parse_args()
    index, of = map(int, args.part.split("/"))
    print(part(Path("verify.sh").read_text(), index, of, args.keep_going), end="")
