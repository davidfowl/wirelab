"""Check that tests/library/upload_trailers.py rejects a client with one trailer check removed.

Each altered build must fail its own case. The unaltered copy passes them all.
Pass library names and check names to run only those. Rattle is built with rustc
here, so its runs carry no native verdict."""
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evidence.altered import CHECKS, builds, selection
from tests.library.upload_trailers import CASES, EARLY, NAMES, check

CS, CS_WIRE, CS_APP = "src/csharp/ClientUpload.cs", "src/csharp/ClientWire.cs", "src/csharp/Application.cs"
BL, RS = "src/blood/client_upload.blood", "src/rattle/src/source.rs"
# check removed: (the case that must fail, C#, Blood, Rattle)
CHANGES = {
    "announce the names": ("one",
        (CS_WIRE, "if (announced != null) output.Field(", "if (announced is { Length: 0 }) output.Field("),
        (BL, '    tx.push_str("Trailer: ")\n    tx.push_bytes(line.view_of())\n    tx.push_str("\\r\\n")\n', ""),
        ("src/rattle/src/connection.rs", "if let Some(names) = announced {", "if let Some(names) = announced.filter(|_| false) {")),
    "send only trailer names we know": ("a framing field",
        (CS, "if (!TrailerName(names[i]) || ", "if ("),
        (BL, "|| !trailer_name(name) ", ""),
        (RS, "if !trailer_name(name) || ", "if ")),
    "a name is announced once": ("a name twice",
        (CS, " || Announced(names.AsSpan(0, i), names[i])", ""),
        (BL, "        for j in 0..i { if same(name, names[j]) { return false } }\n", ""),
        (RS, " || announced(&self.names[..i], name)", "")),
    "limit the names": ("101 names",
        (CS, "{ Count: > 0 and <= Limits.Fields }", "{ Count: > 0 }"),
        (BL, "    if names.len() > MAX_FIELDS { return false }\n", ""),
        (RS, " || self.names.len() > message::MAX_FIELDS", "")),
    "send only announced fields": ("a field that was not announced",
        (CS, " || !Announced(announced, name)", ""),
        (BL, "        } else { return false }\n        if !response", "        }\n        if !response"),
        (RS, "            if !announced(self.names, name) { return Err(io::ErrorKind::InvalidInput.into()); }\n", "")),
    "a value has no line break": ("a line break in a value",
        (CS_APP, " || value.AsSpan().ContainsAnyExcept(FieldText)", ""),
        (BL, "        for b in value { if b != 9 && (b < 32 || b > 126) { return false } }\n", ""),
        ("src/rattle/src/lib.rs", "            || !value.iter().all(|&c| c == 9 || (32..=126).contains(&c))", "")),
    "limit the fields": ("101 fields",
        (CS, "++count > Limits.Fields || ", "++count > 1000 || "),
        (BL, "    if fields.len() > MAX_FIELDS { return false }\n", ""),
        (RS, "        if fields.len() > message::MAX_FIELDS { return Err(io::ErrorKind::InvalidInput.into()); }\n", "")),
    "limit the section": ("a section over 64 KiB",
        ("src/csharp/ResponseBuffer.cs", "if (Count - sectionStart + size > Limits.SectionBytes) throw", "if (Count - sectionStart + size > 2 * Limits.SectionBytes) throw"),
        (BL, "        if end.len() - start + 2 > MAX_SECTION_BYTES { return false }\n", ""),
        ("src/rattle/src/lib.rs", "        if bytes.len() - start > message::SECTION { return None; }", "        if bytes.len() - start > 2 * message::SECTION { return None; }")),
    "stop when the callback fails": ("a failed callback",
        (CS, "await late.Read(cancellation) ??", "await Task.Run(async () => { try { return await late.Read(cancellation); } catch (IOException) { return []; } }) ??"),
        (BL, "&& !finish(mut fields) { return false }", "{ let _ = finish(mut fields) }"),
        (RS, "(self.read)()?", "(self.read)().unwrap_or_default()")),
    "a refusal stops the upload": (EARLY,
        (CS_WIRE, "=> writing && status >= 400;", "=> writing && status >= 500;"),
        ("src/blood/connection.blood", "    writing && status >= 400\n", "    writing && status >= 500\n"),
        ("src/rattle/src/lib.rs", "(writing && status >= 400) as u8", "(writing && status >= 500) as u8")),
}
# The same limit is checked again a line later, so these need a second edit.
AND = {
    ("csharp", "limit the section"): (CS, " throw new InvalidDataException(\"Trailers too large\");", " { }"),
    ("rattle", "limit the section"): (RS, "        if end.len() - start + 2 > message::SECTION { return Err(io::ErrorKind::InvalidInput.into()); }\n", ""),
}


def attempt(listener, language, command, cases, names):
    try:
        check(listener, language, command, cases, names)
    except AssertionError as error:
        return str(error)


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    languages, rules = selection(sys.argv[1:], CHANGES)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(10)
        for language in languages:
            column = 1 + ("csharp", "blood", "rattle").index(language)
            edits = {rule: [CHANGES[rule][column], *([AND[language, rule]] if (language, rule) in AND else [])] for rule in rules}
            for rule, command in builds(language, rules, CHECKS, edits):
                if rule is None:
                    problem = attempt(listener, language, command, CASES, NAMES)
                    assert problem is None, problem
                    print(f"{language}: the unaltered copy passed", flush=True)
                    continue
                case = CHANGES[rule][0]
                problem = attempt(listener, language, command, [c for c in CASES if c[0] == case], [n for n in NAMES if n[0] == case])
                assert problem and case in problem, f"{language}: nothing failed without {rule!r}: {problem}"
                print(f"{language}: caught without {rule!r}. {problem[:140]}", flush=True)


if __name__ == "__main__":
    main()
