"""Check that the target, early refusal and 426 tests reject altered C#, Blood and Rattle libraries.

Each change takes one rule out of a copy of a library and must fail the test
for that rule with the message given here. Rattle is built with rustc, so its
runs carry no native verdict."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import altered
from tests.library import early_refusal, targets, upgrade_required
from tests.library.handlers import APPS

AUTHORITY = "absolute-form, another host: /authority gave [(200, b'a.test')]"
FIELD = "absolute-form, another host: /host gave [(200, b'a.test')]"
SERVED = "https target: status [200, 200]"
CAPITALS = "https target in capitals: status [200, 200]"
UNNAMED = "a 426 to GET, HTTP/1.1, reuse: [b'Content-Length: 3', b'X-Test: planned']"
UNLISTED = "a 426 to GET, HTTP/1.1, reuse: [b'Content-Length: 3', b'Upgrade: fixture/1', b'X-Test: planned']"
WITHOUT = "status 426 without a protocol to name"
COUNT = "97 fields on a 426: status 426"
RULES = {
    "give the handler the Host field for an absolute-form target": (targets, AUTHORITY),
    "leave the ignored Host among the headers": (targets, FIELD),
    "serve an https target": (targets, SERVED),
    "compare the scheme with its case": (targets, CAPITALS),
    "send 426 without Upgrade": (upgrade_required, UNNAMED),
    "send Upgrade without its connection option": (upgrade_required, UNLISTED),
    "send 426 with no protocol configured": (upgrade_required, WITHOUT),
    "leave the Upgrade line out of the field count": (upgrade_required, COUNT),
}
# For each rule and library: the file, the text there and what replaces it.
CHANGES = {
    "csharp": [
        ("src/csharp/Server.cs", "SelectAuthority(absolute, host)", "host"),
        ("src/csharp/ServerApplication.cs", 'if (headers[i].Name == "host") headers[i] =', 'if (headers[i].Name == "none") headers[i] ='),
        ("src/csharp/Server.cs", "                if (Misdirected(target)) throw new Rejection(421);\n", ""),
        ("src/csharp/Target.cs", 'target.StartsWith("https://",StringComparison.OrdinalIgnoreCase);', 'target.StartsWith("https://",StringComparison.Ordinal);'),
        ("src/csharp/Application.cs", "        if (required != null)\n", "        if (required == \"\")\n"),
        ("src/csharp/Application.cs", ' : "Connection: Upgrade\\r\\n"u8', ' : ""u8'),
        ("src/csharp/Application.cs", '? options.UpgradeProtocol ?? throw new InvalidDataException("426 without an upgrade protocol") : null;',
         "? options.UpgradeProtocol : null;"),
        ("src/csharp/Application.cs", " - (required != null ? 1 : 0);", ";"),
    ],
    "blood": [
        ("src/blood/application.blood", "            req.request.authority = std.mem.replace<std.bytes.Bytes>(mut req.host, std.bytes.Bytes.new())\n",
         '            for i in 0..req.request.headers.len() {\n                if same(req.request.headers[i].name.view_of(), "host") { req.request.authority.push_bytes(req.request.headers[i].value.view_of()) }\n            }\n'),
        ("src/blood/application.blood", "            one_authority(mut req.request)\n", ""),
        ("src/blood/application.blood", "        if status == 0 && misdirected(req.request.target.view_of()) { status = 421 }\n", ""),
        ("src/blood/server.blood", '    target.len >= 8 && same(target[0..8], "https://")\n', '    target.len >= 8 && std.bytes.eq(target[0..8], b"https://")\n'),
        ("src/blood/application.blood", "    if required { advertise_upgrade(mut tx, close, protocol) }\n", ""),
        ("src/blood/application.blood", 'tx.push_str("Connection: Upgrade\\r\\nUpgrade: ")', 'tx.push_str("Upgrade: ")'),
        ("src/blood/application.blood", "    if required && protocol.len == 0 { return .Invalid }\n", ""),
        ("src/blood/application.blood", " - announcement - advertised {", " - announcement {"),
    ],
    "rattle": [
        ("src/rattle/src/target.rs", "    Some((target, origin.to_string()))\n", "    Some((target, host.to_string()))\n"),
        ("src/rattle/src/message.rs", '            if name == "host" {\n                *value =', '            if name == "none" {\n                *value ='),
        ("src/rattle/src/lib.rs", "            if h.misdirected {\n", "            if false {\n"),
        ("src/rattle/src/target.rs", 'start.eq_ignore_ascii_case(b"https://")', 'start == b"https://"'),
        ("src/rattle/src/lib.rs", "        if let Some(protocol) = required {\n", '        if let Some(protocol) = required.filter(|name| name.is_empty()) {\n'),
        ("src/rattle/src/lib.rs", '            Self::append_field(&mut head, "Connection", if close { b"close, Upgrade" } else { b"Upgrade" }, 0)?;\n', ""),
        ("src/rattle/src/lib.rs", "if self.status == 426 { Some(protocol?) }", "if self.status == 426 { protocol }"),
        ("src/rattle/src/lib.rs", " + required.is_some() as usize > slots", " > slots"),
    ],
}

# More rules, each with its own test, message and list of replacements.
NUL = "an encoded NUL: /%00: status [500]"
LATE = "a target that is only a query: no refusal and close in 3 s"
MORE = {
    "csharp": [
        ("accept an encoded NUL", targets, NUL,
         [("src/csharp/Target.cs", "            if (text[i + 1] == '0' && text[i + 2] == '0') return false;\n", "")]),
        ("read on before judging the target", early_refusal, LATE,
         [("src/csharp/Server.cs", "                var (path, absolute) = Target(method, target);\n",
           "                await RequestLine(false);\n                var (path, absolute) = Target(method, target);\n")]),
    ],
    "blood": [
        ("accept an encoded NUL", targets, NUL,
         [("src/blood/target.blood", "            if d[i+1] == 48 && d[i+2] == 48 { return false }\n", "")]),
        ("read on before judging the target", early_refusal, LATE,
         [("src/blood/server.blood", "        let err = start_line(mut policy, buf.view_of(), mut req)\n",
           "        let next = std.bytes.Bytes.new()\n        if bounded_line(peer, mut rx, mut next, until, MAX_LINE_BYTES, feed)? != 0 { return 400 }\n"
           "        let err = start_line(mut policy, buf.view_of(), mut req)\n")]),
    ],
    "rattle": [
        ("accept an encoded NUL", targets, NUL,
         [("src/rattle/src/target.rs", '            if &bytes[i + 1..i + 3] == b"00" { return false; }\n', "")]),
        ("read on before judging the target", early_refusal, LATE,
         [("src/rattle/src/message.rs", "    let routed = if response_to.is_none() {\n",
           "    let mut next = Vec::new();\n    if response_to.is_none() && !line(reader, &mut next, LINE_WIRE)? { return None; }\n    let routed = if response_to.is_none() {\n")]),
        ("judge the fields at the end of the head", early_refusal, "a bad Host: no refusal and close in 3 s",
         [("src/rattle/src/message.rs", "        see(&key, value)?;\n", ""),
          ("src/rattle/src/message.rs", "        if raw.is_empty() {\n            return Some(());\n",
           "        if raw.is_empty() {\n            for field in &result { let field: &(String, Vec<u8>) = field; see(&field.0, &field.1)?; }\n            return Some(());\n")]),
        ("check the body limit before the expectation", early_refusal, "over this listener's limit and an unknown expectation: status [413]",
         [("src/rattle/src/lib.rs", "            if h.refused_expectation {\n",
           "            if h.size > self.options.max_body_bytes { return self.reject(reader.get_mut(), \"413 Content Too Large\"); }\n            if h.refused_expectation {\n")]),
    ],
}


def run(name, command, test):
    with altered.swapped(APPS, name, (command, APPS[name][1])):
        try:
            test.check(name)
        except (AssertionError, OSError) as error:
            return str(error) or type(error).__name__


for name in sys.argv[1:] or CHANGES:
    assert len(CHANGES[name]) == len(RULES)
    expected = {**RULES, **{change: (test, message) for change, test, message, _ in MORE[name]}}
    edits = {**{rule: [edit] for rule, edit in zip(RULES, CHANGES[name])}, **{change: many for change, _, _, many in MORE[name]}}
    for change, command in altered.builds(name, expected, altered.CHECKS, edits):
        if change is None:
            for test in (targets, early_refusal, upgrade_required):
                error = run(name, command, test)
                assert error is None, f"{name}: {error}"
            continue
        test, message = expected[change]
        error = run(name, command, test)
        assert error and message in error, f"{name}, {change}: {error}"
        print(f"{name}: caught {change}: {error[:150]}", flush=True)
