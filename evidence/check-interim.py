"""Check that tests/library/interim.py rejects a client with one interim reply rule removed.

Each altered build must fail its own case. The unaltered copy passes them all.
Pass library names and rule names to run only those. Rattle is built with rustc
here, so its runs carry no native verdict."""
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evidence.altered import CHECKS, builds, selection
from tests.library.interim import CASES, check

CS, BL, RS = "src/csharp/ClientWire.cs", "src/blood/connection.blood", "src/rattle/src/connection.rs"
WAITING = "                remaining--;\n                if (observer != null) await ReportInterimAsync(status);\n"
# rule removed: (the case that must fail, C#, Blood, Rattle)
CHANGES = {
    "report a reply before the final one": ("two hints before a reply",
        (CS, "                if (observer != null) await ReportInterimAsync(status);\n                continue;", "                continue;"),
        (BL, "if state.observe && !interim(", "if state.observe && waiting && !interim("),
        (RS, "            out.report(h.status, h.fields)?;\n", "")),
    "report a reply during the wait for 100": ("hints while the client waits for 100",
        (CS, WAITING, "                remaining--;\n"),
        (BL, "if state.observe && !interim(", "if state.observe && !waiting && !interim("),
        (RS, "                out.report(h.status, h.fields).ok_or(io::ErrorKind::Other)?;\n", "")),
    "stop when the function fails": ("a function that fails",
        (CS, "        try { await observer!(new(status, fields), token); }\n        catch (Exception) when (NoteCaller()) { throw; }\n", "        try { await observer!(new(status, fields), token); } catch (System.IO.IOException) { }\n"),
        (BL, "if state.observe && !interim(status.to_u16(), std.mem.replace<Vec<Field>>(mut msg.request.headers, [])) {",
         "if state.observe && !interim(status.to_u16(), std.mem.replace<Vec<Field>>(mut msg.request.headers, [])) && false {"),
        (RS, "        self.error = interim(status, fields).err();\n", "        let _ = interim(status, fields);\n")),
    "a hint belongs to one request": ("hints for two requests in a pipeline",
        ("src/csharp/ClientPipeline.cs", "observer = observers[i];", "observer = observers[0];"),
        ("src/blood/pipeline.blood", "interim(i, status, fields)", "interim(0, status, fields)"),
        (RS, "Delivery::new(&stop, Sink::Memory(&mut body), options.max_response_body_bytes, request.interim);",
         "Delivery::new(&stop, Sink::Memory(&mut body), options.max_response_body_bytes, requests[0].interim);")),
    "limit the replies": ("17 hints",
        (CS, "if (remaining-- == 0) throw", "if (remaining-- == -100) throw"),
        (BL, "            if state.remaining == 0 { return .None }\n            state.remaining -= 1\n", ""),
        (RS, "            remaining = remaining.checked_sub(1)?;\n", "")),
}


def attempt(listener, language, command, cases):
    try:
        check(listener, language, command, cases)
    except (AssertionError, OSError) as error:
        return f"{type(error).__name__} {error}"


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    languages, rules = selection(sys.argv[1:], CHANGES)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(10)
        for language in languages:
            column = 1 + ("csharp", "blood", "rattle").index(language)
            edits = {rule: CHANGES[rule][column] for rule in rules}
            for rule, command in builds(language, rules, CHECKS, edits):
                if rule is None:
                    problem = attempt(listener, language, command, CASES)
                    assert problem is None, problem
                    print(f"{language}: the unaltered copy passed", flush=True)
                    continue
                problem = attempt(listener, language, command, [case for case in CASES if case[0] == CHANGES[rule][0]])
                assert problem, f"{language}: nothing failed without {rule!r}"
                print(f"{language}: caught without {rule!r}. {problem[:140]}", flush=True)


if __name__ == "__main__":
    main()
