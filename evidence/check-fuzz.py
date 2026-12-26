"""Check that the differential fuzzer catches an altered C#, Blood or Rattle parser within its budget.

Each altered build has one parsing rule removed from a copy of one library
(evidence/altered.py). The fuzzer then runs with the same seed and budget as
in verify.sh against that build and the two unchanged servers, up to the first
difference. The altered server must be the odd one out, and the shortened input
must break the rule that was removed. The unchanged copy of each library must
give no difference over the whole budget.

    python evidence/check-fuzz.py [csharp|blood|rattle] ["rule name" ...]"""
import ast
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import altered
from tests.fuzz import differential

SEED, CASES = 1, 4000


def bad_chunk_end(data):
    """Whether some chunk's data is followed by anything but CR LF."""
    body = data.partition(b"\r\n\r\n")[2]
    while size := re.match(rb"([0-9A-Fa-f]+)\r\n", body):
        count = int(size[1], 16)
        if count == 0:
            return False
        body = body[size.end() + count:]
        if body[:2] != b"\r\n":
            return True
        body = body[2:]
    return False


# rule removed: what the shortened input must hold
RULES = {
    "accept a bare LF as a line end": rb"(?<!\r)\n",
    "skip any two bytes after chunk data": bad_chunk_end,
    "ignore the codings after chunked": rb"(?i)\ntransfer-encoding:[^\r\n]*chunked[ \t]*,[ \t]*[^\s,]",
    "accept a field line that starts with a space": rb"\r\n[ \t]",
    "finish a body at the last chunk size": rb"\r\n0+\r\n(?!\r\n)",
    "accept a second Transfer-Encoding line": rb"(?is)\ntransfer-encoding:.*\ntransfer-encoding:",
    "accept an empty Transfer-Encoding element": rb"(?i)\ntransfer-encoding:(?:[^\r\n]*,)?[ \t]*(?:,|\r\n)",
    "accept a well-formed chunk extension": rb"\r\n[0-9A-Fa-f]+[ \t]*;",
    "accept a repeated Content-Length": rb"(?is)\ncontent-length:(?:[^\r\n]*,|.*\ncontent-length:)",
    "send a 505 with no text": rb" HTTP/[02-9]\.[0-9]\r\n",
    "answer 400 for a long target": rb"\A(?:\r\n)?[^\r\n]{8193}",
    "accept two credentials in one field": rb"(?i)authorization:[^\r\n]*,",
    "ignore quotes in credentials": rb"(?i)authorization:[^\r\n]*\"",
}


def reason(failure, language, breaks):
    """Why this difference is not the one the altered build should cause, or None."""
    first, *rest = failure.splitlines()
    head, found, shown = first.partition(": the servers disagree on ")
    if not found:
        return "not a difference between the servers"
    replies = dict(line.strip().split(": ", 1) for line in rest)
    altered_reply = replies.pop(language)
    if len(set(replies.values())) != 1 or altered_reply in replies.values():
        return "the altered server is not the odd one out"
    if any("<no close" in reply or "Error>" in reply for reply in [altered_reply, *replies.values()]):
        return "a timeout or a broken connection proves nothing"
    data = ast.literal_eval(shown)
    if not (breaks(data) if callable(breaks) else re.search(breaks, data)):
        return "the input does not break the rule that was removed"


languages, rules = altered.selection(sys.argv[1:], RULES)
for language in languages:
    for rule, command in altered.builds(language, [rule for rule in rules if language in altered.EDITS[rule]]):
        with altered.swapped(differential.COMMANDS, language, command):
            failures = differential.run(list(differential.COMMANDS), SEED, CASES, limit=1)[0]
        if rule is None:
            assert not failures, f"{language}, the unchanged copy:\n" + "\n".join(failures)
            print(f"{language}: the unchanged copy: no difference in {CASES} inputs", flush=True)
            continue
        assert failures, f"{language}, {rule}: the fuzzer found nothing in {CASES} inputs"
        wrong = reason(failures[0], language, RULES[rule])
        assert not wrong, f"{language}, {rule}: {wrong}:\n{failures[0]}"
        print(f"{language}: caught {rule}: {failures[0].splitlines()[0][:170]}", flush=True)
