"""Check evidence/RFC9112.md, the list of RFC requirements and the tests that hold them.

Every row that binds a server or a client must have a public test, a fixture test or proof,
or a written exception, unless it is a filed gap. Every cited test must exist under the cited
name and run in verify.sh, every cited document and heading must exist, and the counts at
the top must be right. Then each control changes one thing and must be refused.

`--text DIR` also compares the quotes with rfc9110.xml and rfc9112.xml in DIR and requires
that no sentence is missing. RFC9112.md says where to get the two files."""
import argparse
import ast
from collections import Counter
from functools import cache
import importlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "evidence/RFC9112.md"
KINDS = ("public", "fixture", "exception", "gap")
# Test files that talk to servers, or for client rows to clients, built on the public API of each library.
SERVERS = {f"tests/library/{name}.py" for name in (
    "rfc9112 framing_edges cve_public legacy boundaries consumers deadlines teardown early_hints handlers "
    "response_fields response_injection response_trailers chunk_metadata idle_slots isolation "
    "targets upgrade_required").split()} | {
    "tests/server/upgrade/Loopback.cs", "tests/server/upgrade/blood/run.py", "tests/server/upgrade/rattle/run.py",
    "tests/server/duplex/blood/run.py"}
KIT = {f"conformance/{name}.py" for name in "run source download pipeline forward tunnel handoff".split()}
CLIENTS = {f"tests/library/{name}.py" for name in "client_rules client_shared client_hold client_close client_framing client_reuse clients".split()} | KIT
# How verify.sh runs a file whose module name it does not spell out.
RUN_BY = {"tests/server/upgrade/Loopback.cs": "dotnet run --project tests/server/upgrade",
          **{path: "conformance/suite.py conformance/project.json --require client" for path in KIT},
          "tests/framing/authority.py": "tests.direct_checks", "tests/direct_checks.py": "tests.direct_checks"}
WORD = re.compile(r"\b(MUST NOT|MUST|SHOULD NOT|SHOULD|NOT RECOMMENDED|RECOMMENDED|REQUIRED|SHALL NOT|SHALL|MAY|OPTIONAL)\b")
LINK = re.compile(r"\[((?:\\.|[^\]\\])+)\]\(([^)\s]+)\)")
# The roles that neither our servers nor our clients play. TLS is the business of a proxy.
OTHERS = re.compile(r"(Proxy or other intermediary|Tunnel intermediary|Cache|TLS server|Client over TLS|Application"
                    r"|Author of a coding or field definition)\b")
# A sentence that names any sender or recipient binds a client too, so it needs a client row.
# So does one that names a client, and one that never says who is bound.
SHARED = re.compile(r"\b(?:senders?|recipients?|implementations?)\b|server or client|client or server|SHOULD be treated as an error"
                    r"|^(?!.*\bservers?\b)", re.I)
# These cannot bind our clients. Each has a part of the sentence and the reason.
SERVER_ONLY = {
    "Although the request-line grammar rule": "only a server reads a request line",
    "Recipients of an invalid request-line": "only a server reads a request line",
    "A recipient SHOULD NOT attempt to autocorrect": "only a server reads a request line",
    "is applied to a response's content": "only a server writes a response",
    "A recipient that parses a timestamp value": "the clients hand every date to the caller as bytes",
    "Recipients of a timestamp value in rfc850-date": "the clients hand every date to the caller as bytes",
    "contains one or more timestamps defined as HTTP-date": "the clients write no date",
    "additional whitespace in an HTTP-date": "the clients write no date",
    "A sender that generates a Date header field": "the clients write no date",
    "A sender MUST NOT generate a trailer field unless": "the clients cannot send trailers",
    "one or more trailer fields in a message SHOULD": "the clients cannot send trailers",
    "101 (Switching Protocols) response MUST send": "only a server writes a response",
    "Such protocol downgrades SHOULD NOT": "only a server writes a response",
    "The first line of a response message is the status-line": "only a server writes a response",
    'a request for an "https" resource MUST be rejected': "only a server rejects a request",
}
# The functions of the client tests that check something. The others are helpers, and no evidence.
CHECKING = {f"tests/library/{name}" for name in (
    "client_shared.py bad_fields()", "client_close.py check()", "client_framing.py check()", "client_reuse.py later()",
    "client_reuse.py together()", "clients.py invalid()")} | {f"conformance/{name}" for name in (
    "download.py schedules()", "forward.py cases()", "handoff.py boundary_cases()", "handoff.py request()", "handoff.py status_cases()",
    "pipeline.py observe()", "pipeline.py schedules()", "source.py observe()", "tunnel.py cases()")}
# A MUST or SHOULD can be listed as a rule that never applies only if it is one of these.
NEVER = ("authority component is missing or undefined", "applied to a request's content", "a sender of TE MUST also send",
         "A server that does not support persistent connections", "A client that does not support persistent connections",
         "When retrying pipelined requests", "SHOULD generate RWS",
         "MUST NOT generate BWS", "quoted-pair in a quoted-string", "quoted-pair in a comment", "An origin server without a clock",
         "a response message without a Date header field")
# The sections the table covers: RFC 9112 2 to 9 and 11, and the parts of RFC 9110 named in #126.
SCOPE = {"9112": r"([2-9]|11)(\.|$)", "9110": r"(2\.5|[567]|8\.6|9\.3\.[26]|10\.1\.1|15\.2|15\.6\.6)(\.|$)"}


class Row:
    def __init__(self, table, section, level, sentence, *rest):
        self.table, self.section, self.level, self.sentence, self.rest = table, section, level, sentence, rest


def plain(cell):
    return re.sub(r"\\([\\*_|\[\]<>#`])", r"\1", cell).strip()


def rows(text):
    """The rows of the four tables, in order."""
    table, found = None, []
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("## "):
            table = {"## Requirements on a server": "server", "## Requirements on a client": "client",
                     "## Requirements on other roles": "role",
                     "## Permissions and rules that never apply": "permission"}.get(line)
        if table is None or not re.match(r"\| 91\d\d §", line):
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line)[1:-1]]
        assert len(cells) == {"server": 6, "client": 6, "role": 4, "permission": 4}[table], f"line {number}: {len(cells)} cells"
        found.append(Row(table, *cells))
    return found


@cache
def names(path):
    """What a citation of this file may name: its cases and its functions."""
    source = (ROOT / path).read_text()
    if not path.endswith(".py"):
        return source
    found = {node.name + "()" for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)}
    if path == "conformance/run.py":  # Its cases are data. Only the client profiles belong here.
        cases = json.loads((ROOT / "conformance/cases.json").read_text())["cases"]
        found |= {case["id"] for case in cases if case["id"].split(".")[0] in ("client", "client-api", "duplex", "expect", "eof")}
    if path.startswith("tests/library/"):
        module = importlib.import_module(path[:-3].replace("/", "."))
        if hasattr(module, "names"):
            found |= module.names()
        elif path in CLIENTS and hasattr(module, "CASES"):  # The second column is the mode of the client.
            found |= {case[0] for case in module.CASES}
        elif hasattr(module, "CASES"):  # The name is in the first or the second column.
            found |= {item for case in module.CASES for item in case[:2] if isinstance(item, str)}
        elif hasattr(module, "note_cases"):
            found |= {case[0] for case in module.note_cases()}
    return found


@cache
def headings(path):
    """The anchors GitHub gives the headings of a document."""
    found = Counter()
    for line in (ROOT / path).read_text().splitlines():
        if match := re.match(r"#+ (.*)", line):
            title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", match[1]).strip().lower()
            found[re.sub(r"[^\w\- ]", "", title).replace(" ", "-")] += 1
    return found


def evidence(cell, verify, public=SERVERS):
    """Check each link of a cell. Return the public tests, other tests, documents and issues it names."""
    tests, others, documents, issues = [], [], [], []
    for label, target in LINK.findall(cell):
        label = plain(label)
        if issue := re.fullmatch(r"https://github\.com/davidfowl/wirelab/issues/(\d+)", target):
            assert label == "#" + issue[1], f"{label} links to #{issue[1]}"
            issues.append(int(issue[1]))
            continue
        assert target.startswith("../") or "/" not in target, f"{target} is not a link into this repository"
        target, _, anchor = target.partition("#")
        path = target[3:] if target.startswith("../") else "evidence/" + target
        assert (ROOT / path).is_file(), f"{path} does not exist"
        if path.startswith("tests/") or path in KIT:
            assert label in names(path), f"{path} has no case or function named {label!r}"
            run = RUN_BY.get(path, path[:-3].replace("/", "."))
            assert re.search(rf"^[^#\n]*{re.escape(run)}(\s|$)", verify, re.M), f"verify.sh does not run {path}"
            (tests if path in public else others).append((path, label))
        else:
            assert not anchor or anchor in headings(path), f"{path} has no heading #{anchor}"
            documents.append(path)
    return tests, others, documents, issues


def check(text, verify, coverage):
    """Every rule of the table. Returns the number of rows of each kind."""
    listed, counts, cited = rows(text), Counter(), set()
    filed = {}
    for row in listed:
        where = f"RFC {row.section}, {plain(row.sentence)[:60]!r}"
        try:
            words = list(dict.fromkeys(WORD.findall(plain(row.sentence))))
            assert words and row.level == ", ".join(words), f"level {row.level!r}, the sentence has {words}"
            if row.table not in ("server", "client"):
                assert row.rest[0], "no role" if row.table == "role" else "no answer"
                assert row.table != "role" or OTHERS.match(row.rest[0]), "a role that may be ours"
                assert row.table != "permission" or set(words) <= {"MAY", "OPTIONAL"} or sum(part in plain(row.sentence) for part in NEVER) == 1, \
                    "a MUST or SHOULD that is not on the list of rules that never apply"
                evidence(row.rest[0], verify)
                counts[row.table] += 1
                continue
            answer, kind, cell = row.rest
            assert answer, "no answer"
            assert kind in KINDS, f"held by {kind!r}"
            tests, others, documents, issues = evidence(cell, verify, SERVERS if row.table == "server" else CLIENTS)
            helpers = [label for path, label in tests if row.table == "client" and label.endswith("()") and f"{path} {label}" not in CHECKING]
            assert not helpers, f"{helpers} only help a test"
            specs = [path for path in documents if path.startswith("spec/") or path == "evidence/LINES.md"]
            if kind == "public":
                assert tests, f"no test on the public {row.table}s"
                assert not issues, "an open issue in a row that is not a gap"
            elif kind == "fixture":
                assert others or documents, "no test and no proof"
                assert not tests, "a public test in a row held only by a fixture"
            elif kind == "exception":
                assert specs, "an exception with no spec file"
                assert tests or row.table == "server", "a client exception with no public test of what we chose"
            else:
                assert issues, "a gap with no issue"
            counts[kind if row.table == "server" else "client " + kind] += 1
            cited.update(tests)
            for path, label in tests:
                if kind == "gap" and path == "tests/library/rfc9112.py":
                    filed.setdefault(label, set()).update(issues)
        except AssertionError as error:
            raise AssertionError(f"{where}: {error}") from None
    assert counts["public"] > 50, "the table was not read"
    assert not re.search(r"^(<{7}|={7}|>{7})", text, re.M), "a merge conflict is still in the file"
    # A client row may repeat a sentence about any sender or recipient that the servers answer differently.
    seen = Counter((row.table == "client", row.section, row.sentence) for row in listed)
    assert max(seen.values()) == 1, f"listed twice: {seen.most_common(1)}"
    shared = [(row.section, plain(row.sentence)) for row in listed if row.table == "server" and SHARED.search(plain(row.sentence))]
    answered = {(row.section, plain(row.sentence)) for row in listed if row.table == "client"}
    unused = [part for part in SERVER_ONLY if sum(part in sentence for _, sentence in shared) != 1]
    assert not unused, f"not one shared sentence each: {unused}"
    for entry in shared:
        excused = any(part in entry[1] for part in SERVER_ONLY)
        assert (entry in answered) != excused, f"RFC {entry[0]}, {entry[1][:60]!r}: a shared rule needs a client row or a reason, not both"
    # The gaps that rfc9112.py records and the gaps of the table are the same gaps.
    gaps = importlib.import_module("tests.library.rfc9112")
    recorded = {row[1]: row[-1] for row in gaps.GAPS}
    assert set(filed) == set(recorded), f"gaps in only one place: {set(filed) ^ set(recorded)}"
    for label, issue in recorded.items():
        assert issue in filed[label], f"{label!r} is #{issue} in rfc9112.py and {filed[label]} in the table"
    top = text.split("\n## ", 1)[0]
    for label, value in (("Requirements on a server", sum(counts[kind] for kind in KINDS)), ("Held by a public test", counts["public"]),
                         ("Held only by a fixture test or a proof", counts["fixture"]), ("Deliberate exceptions", counts["exception"]),
                         ("Filed gaps", counts["gap"]),
                         ("Requirements on a client", sum(counts["client " + kind] for kind in KINDS)),
                         ("Client: held by a public test", counts["client public"]), ("Client: held only by a fixture test or a proof", counts["client fixture"]),
                         ("Client: deliberate exceptions", counts["client exception"]), ("Client: filed gaps", counts["client gap"]),
                         ("Requirements on other roles", counts["role"]), ("Permissions and rules that never apply", counts["permission"])):
        assert f"| {label} | {value} |" in top, f"the top does not say {value} for {label!r}"
    for _, target in LINK.findall(text):
        path, _, anchor = target.partition("#")
        if not target.startswith("https://"):
            path = (path[3:] if path.startswith("../") else "evidence/" + path) if path else "evidence/RFC9112.md"
            assert (ROOT / path).exists(), f"{path} does not exist"
            assert not anchor or anchor in headings(path), f"{path} has no heading #{anchor}"
    assert "](../docs/COVERAGE.md)" in top and "](../evidence/RFC9112.md)" in coverage, "docs/COVERAGE.md and this file must link to each other"
    assert re.search(r"^[^#\n]*tests\.library\.rfc9112(\s|$)", verify, re.M), "verify.sh does not run tests.library.rfc9112"
    return counts, cited


def controls(text, verify, coverage):
    """Change one thing at a time. Every change must be refused."""
    lines = text.splitlines(keepends=True)
    public = [line for line in lines if re.match(r"\| 91\d\d §", line) and " | public | " in line]
    exception = next(line for line in lines if " | exception | " in line)
    refused = 0

    def refuse(what, changed, verify=verify, coverage=coverage):
        nonlocal refused
        assert (changed, verify, coverage) != (text, *originals), f"control {what!r} changed nothing"
        try:
            check(changed, verify, coverage)
        except AssertionError as error:
            print(f"Refused, {what}: {str(error).splitlines()[0][:170]}")
            refused += 1
            return
        raise RuntimeError(f"accepted a table with {what}")

    originals = verify, coverage
    # A test renamed in the table, and the same test renamed in its own file.
    module = importlib.import_module("tests.library.framing_edges")
    kept, label = module.CASES, "one empty line before the request"
    refuse("a cited case that does not exist", text.replace(f"[{label}]", "[one blank line before the request]"))
    module.CASES = [("renamed", *case[1:]) if case[0] == label else case for case in kept]
    names.cache_clear()
    try:
        check(text, verify, coverage)
    except AssertionError as error:
        assert label in str(error), error
        print("A renamed case is refused:", error)
        refused += 1
    else:
        raise RuntimeError("accepted a table that cites a renamed case")
    module.CASES = kept
    names.cache_clear()
    bare = re.sub(r"\| public \| .* \|$", "| public | |", public[0].rstrip("\n")) + "\n"
    refuse("a public row with no test", text.replace(public[0], bare))
    refuse("an exception with no spec file", text.replace(exception, re.sub(r"\(\.\./spec/[^)]*\)|\(LINES\.md[^)]*\)", "(README.md)", exception)))
    refuse("a gap with no issue", text.replace(public[0], public[0].replace(" | public | ", " | gap | ")))
    refuse("a wrong count", re.sub(r"\| Held by a public test \| (\d+) \|", lambda m: f"| Held by a public test | {int(m[1]) + 1} |", text))
    client = [line for line in lines[lines.index("## Requirements on a client\n"):] if " | public | " in line][0]
    refuse("a client row held only by a server test", text.replace(client, re.sub(
        r"\| public \| .* \|$", "| public | [an empty Host](../tests/library/rfc9112.py) |", client.rstrip("\n")) + "\n"))
    never = next(line for line in lines if "MUST NOT generate BWS" in line)
    twin = next(line for line in lines[lines.index("## Requirements on a client\n"):] if "A recipient MUST parse an HTTP message" in line)
    refuse("a shared rule with no client row", text.replace(twin, ""))
    refuse("a client row moved to the other roles", text.replace(client, "").replace(
        "## Permissions and rules", re.sub(r" \| [^|]* \| public \| .* \|$", " | A client |", client.rstrip("\n")) + "\n\n## Permissions and rules"))
    refuse("a client MUST that never applies", text.replace(client, "").replace(
        never, never + re.sub(r" \| [^|]* \| public \| .* \|$", " | Never applies. |", client.rstrip("\n")) + "\n"))
    for wrong in ("[paths](../tests/library/client_rules.py)", "[main()](../tests/library/client_rules.py)", "[receive()](../conformance/source.py)",
                  "[request()](../tests/library/client_reuse.py)"):
        refuse(f"a client row held by {wrong[:9]}", text.replace(client, re.sub(r"\| public \| .* \|$", f"| public | {wrong} |", client.rstrip("\n")) + "\n"))
    refuse("a leftover merge conflict", "<" * 7 + " HEAD\n" + text)
    refuse("a wrong client count", re.sub(r"\| Client: filed gaps \| (\d+) \|", lambda m: f"| Client: filed gaps | {int(m[1]) + 1} |", text))
    refuse("a row removed", text.replace(public[0], ""))
    refuse("a test that verify.sh does not run", text, verify=verify.replace("tests.library.framing_edges", "tests.library.other"))
    refuse("no link from COVERAGE.md", text, coverage=coverage.replace("../evidence/RFC9112.md", "RFC9112.md"))
    return refused


# The published text, for --text.
def anchors(root):
    found = {}

    def walk(element, prefix):
        for number, section in enumerate(element.findall("section"), 1):
            place = f"{prefix}.{number}" if prefix else str(number)
            found[section.get("anchor")] = place
            walk(section, place)
    walk(root.find("middle"), "")
    return found


def sentences(directory, rfc):
    """(section, sentence) for each sentence of the RFC in SCOPE that has a requirement word."""
    trees = {name: ET.parse(directory / f"rfc{name}.xml").getroot() for name in ("9110", "9112")}
    here, places = anchors(trees[rfc]), {"HTTP": anchors(trees["9110"]), "HTTP11": anchors(trees["9112"])}
    shown = {"HTTP11": "HTTP/1.1"}

    def text(element):
        out = element.text or ""
        for child in element:
            if child.tag == "xref":
                target, rel = child.get("target"), (child.get("{http://purl.org/net/xml2rfc/ext}rel") or "").lstrip("#")
                section = child.get("{http://purl.org/net/xml2rfc/ext}sec") or child.get("section") or places.get(target, {}).get(rel)
                if "".join(child.itertext()).strip():
                    out += "".join(child.itertext())
                elif target in here:
                    out += here[target] if child.get("format") == "counter" else "Section " + here[target]
                else:
                    out += f"Section {section} of [{shown.get(target, target)}]" if section else f"[{shown.get(target, target)}]"
            elif child.tag != "iref":
                out += text(child)
            out += child.tail or ""
        return re.sub(r"\s+", " ", out)

    def split(section, value):
        for sentence in re.split(r'(?<=[.!?])\s+(?=[A-Z"(])', value.strip()):
            if WORD.search(sentence):
                yield section, sentence.strip()

    def walk(element, prefix):
        for number, section in enumerate(element.findall("section"), 1):
            place = f"{prefix}.{number}" if prefix else str(number)
            if re.match(SCOPE[rfc], place):
                children = [child for child in section if child.tag != "section"]
                for index, child in enumerate(children):
                    parts = [child] if child.tag == "t" else [t for t in child.iter() if t.tag == "t" or (t.tag in ("li", "dd") and t.find("t") is None)]
                    for part in parts:
                        value = text(part)
                        after = children[index + 1] if index + 1 < len(children) else None
                        if value.rstrip().endswith(":") and after is not None and after.tag in ("ul", "ol"):
                            # "MUST send either:" and its list are one requirement, unless the items have their own.
                            items = " ".join(text(item).strip() for item in after.findall("li"))
                            if WORD.search(re.split(r"(?<=[.!?])\s", value.strip())[-1]) and not WORD.search(items):
                                value = value.rstrip() + " " + items
                        yield from split(place, value)
            yield from walk(section, place)
    yield from walk(trees[rfc].find("middle"), "")


def compare(text, directory):
    published = [(f"{rfc} §{section}", sentence) for rfc in ("9112", "9110") for section, sentence in sentences(directory, rfc)]
    # A sentence that is in the server and the client table counts once.
    quoted = list(dict.fromkeys((row.section, plain(row.sentence)) for row in rows(text)))
    missing, extra = Counter(published) - Counter(quoted), Counter(quoted) - Counter(published)
    # The two identical sentences of RFC 9112 §9.6 share a row.
    missing = {key for key in missing if key not in quoted}
    assert not missing and not extra, "\n".join([f"not in the table: {key}" for key in missing] + [f"not in the RFC: {key}" for key in extra])
    return len(published)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", type=Path, metavar="DIR", help="compare the quotes with the RFC XML in DIR")
    arguments = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    text, verify = TABLE.read_text(), (ROOT / "verify.sh").read_text()
    coverage = (ROOT / "docs/COVERAGE.md").read_text()
    counts, cited = check(text, verify, coverage)
    print(", ".join(f"{counts[kind]} {kind}" for kind in (*KINDS, *("client " + kind for kind in KINDS), "role", "permission")), "rows.", len(cited), "public tests cited, all present and run by verify.sh")
    print(controls(text, verify, coverage), "altered tables refused")
    if arguments.text:
        print(compare(text, arguments.text), "sentences of the RFC text, each quoted exactly")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    main()
