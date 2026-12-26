"""Check that the framing edge test rejects altered C#, Blood and Rattle servers.

Each altered build has one rule removed from a copy of one library
(evidence/altered.py). It must fail tests/library/framing_edges.py with the
message its change should cause. The unchanged copy of each library must pass.

    python evidence/check-framing-edges.py [csharp|blood|rattle] ["rule name" ...]"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import altered
from tests.library import framing_edges
from tests.library.consumers import EXAMPLES

# rule removed: the message the test must give. The test stops at the first row that fails.
EXPECTED = {
    "accept an empty host label": "Host: .: status 200",
    "accept a repeated Content-Length": {"csharp": "two different lengths in one field: status 200",
                                         "blood": "the same length twice in one field: status 200",
                                         "rattle": "two different lengths in one field: status 200"},
    "accept the same length twice": "the same length on two lines: status 200",
    "accept an empty Transfer-Encoding element": "a comma after chunked: status 200",
    "accept a bare LF as a line end": "a bare LF before the request: status 200",
    "answer 400 for too many field lines": "101 field lines: status 400",
    "answer 400 for a field section past 64 KiB": "a head of 65537 bytes: status 400",
    "send a 505 with no text": "HTTP/2.0 gets a short text: body b''",
    "answer 400 for a long target": "a request line of 8193 bytes: status 400",
    "answer 414 for a long method": "a method of 9000 bytes: status 414",
    "accept two credentials in one field": "Authorization: Basic YTpi, Basic YTpj: status 200",
    "ignore quotes in credentials": "nc=1 , qop = auth: status 400",
    "ignore spaces inside Content-Length": "space inside Content-Length: status 200",
    "let a chunk size wrap at 32 bits": "chunk size that is 5 modulo 2^32: status 200",
    "skip every empty line before a request": "two empty lines before the request: status 200",
    "skip no empty line before a request": "one empty line before the request: status 400",
    "accept two Authorization fields": "two Authorization fields: status 200",
    "keep an HTTP/1.0 connection open": "HTTP/1.0",
    "send 100 Continue to HTTP/1.0": "HTTP/1.0 with Expect: 100-continue: 2 replies",
    "refuse a field name of one letter": "a field name of one letter: status 400",
    "put a body in an error reply": "the error reply has a body of 3 bytes",
}


def run(language, command):
    with altered.swapped(EXAMPLES, language, (command, EXAMPLES[language][1])):
        try:
            framing_edges.check(language)
        except (AssertionError, OSError) as error:
            return str(error) or type(error).__name__


languages, rules = altered.selection(sys.argv[1:], EXPECTED)
for language in languages:
    for rule, command in altered.builds(language, [rule for rule in rules if language in altered.EDITS[rule]]):
        error = run(language, command)
        if rule is None:
            assert error is None, f"{language}, the unchanged copy: {error}"
            continue
        expected = EXPECTED[rule]
        if isinstance(expected, dict):
            expected = expected[language]
        assert error and expected in error, f"{language}, {rule}: {error}"
        print(f"{language}: caught {rule}: {error}", flush=True)
