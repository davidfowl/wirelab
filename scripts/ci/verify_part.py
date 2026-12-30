"""Write the script that one machine of the whole verification runs.

verify.sh takes longer than the six hours that GitHub gives a job. Most of that
is a long list of `python evidence/check-*.py` commands. Each builds what it
alters in a place of its own, and no later command needs what it leaves. Every
machine runs all of verify.sh except for the commands of that list which belong
to the others. A skipped command keeps its line, so a line number in the log is
one of verify.sh.

    python3 -B -m scripts.ci.verify_part 1/3 [--keep-going] > part.sh
"""
import argparse
from pathlib import Path
import re

# One command by itself on its line: no pipe, redirection, list or continuation.
SHARED = re.compile(r"( *)(python (?:-B )?(?:-u )?evidence/check-[\w-]+\.py[^|&;<>\\]*)")
STRICT = "set -euo pipefail"


def shared(script):
    """The numbers of the lines that only one machine runs."""
    return [n for n, line in enumerate(script.split("\n")) if SHARED.fullmatch(line)]


def part(script, index, of, keep_going=False):
    if not 1 <= index <= of:
        raise ValueError(f"no part {index} of {of}")
    lines = script.split("\n")
    if lines.count(STRICT) != 1:
        raise ValueError(f"expected one line {STRICT!r}")
    for turn, n in enumerate(shared(script)):
        if turn % of != index - 1:
            indent, command = SHARED.fullmatch(lines[n]).groups()
            lines[n] = f"{indent}: 'part {turn % of + 1} runs' {command}"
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
