"""Copy a library and one program that uses it, remove one rule from the copy, and build it.

check-fuzz.py, check-framing-edges.py and check-cve-public.py share this file and build the
hello examples. check-targets.py builds the handler checks and brings its own edits.
`EDITS` lists every altered build once: the rule it removes and, per language,
the file, the original text and the text that replaces it. Each checker says
which test must fail on which build. See evidence/MUTATION.md for the table.

Rattle is built with rustc here, not natively, so its runs carry no verdict."""
from pathlib import Path
import contextlib
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUSTC = ["rustc", "--edition=2024", "-A", "dead_code", "-A", "unused_variables", "-O"]
# language: (folders to copy, build steps as (command, folder), command of the built example)
BUILDS = {
    "csharp": (["src/csharp", "examples/csharp"],
               [(["dotnet", "build", "-c", "Release", "--disable-build-servers"], "examples/csharp")],
               ["dotnet", "examples/csharp/bin/Release/net11.0/Example.dll"]),
    "blood": (["src/blood", "examples/blood"],
              [(["blood", "build", "-o", "hello"], "examples/blood")],
              ["examples/blood/hello"]),
    "rattle": (["src/rattle/src", "src/rattle/examples"],
               [([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"], "src/rattle"),
                ([*RUSTC, "--extern", "http11=libhttp11.rlib", "examples/hello.rs", "-o", "hello"], "src/rattle")],
               ["src/rattle/hello"]),
}
# The same for the programs in tests/library/handlers.py.
CHECKS = {
    "csharp": (["src/csharp", "tests/library/csharp"],
               [(["dotnet", "build", "-c", "Release", "--disable-build-servers"], "tests/library/csharp")],
               ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll"]),
    "blood": (["src/blood", "tests/library/blood"],
              [(["blood", "build", "-o", "checks"], "tests/library/blood")],
              ["tests/library/blood/checks"]),
    "rattle": (["src/rattle/src", "src/rattle/checks"],
               [([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"], "src/rattle"),
                ([*RUSTC, "--extern", "http11=libhttp11.rlib", "checks/handler.rs", "-o", "handler"], "src/rattle")],
               ["src/rattle/handler"]),
}
CS, BLOOD, RATTLE = "src/csharp/", "src/blood/", "src/rattle/src/"
CS_SERVER = CS + "Server.cs"
CS_LENGTH_BYTES = r'raw.Span[(name.Length + 1)..].Trim(" \t"u8)'
CS_COUNT = f"length = selected ? Count(value) : Count({CS_LENGTH_BYTES});"
CS_TEXT = f"(selected ? value : Encoding.Latin1.GetString({CS_LENGTH_BYTES}))"

# rule removed: {language: (file, original text, altered text)}
EDITS = {
    # RFC 9112 §2.2 lets a recipient take a bare LF. We require CR LF everywhere
    # (CVE-2022-35256, CVE-2025-22871).
    "accept a bare LF as a line end": {
        "csharp": (CS + "Wire.cs", "switch (LineTable.Step(b, afterCR))", "switch (b == 10 ? 3 : LineTable.Step(b, afterCR))"),
        "blood": (BLOOD + "server.blood",
                  "            let action = line_step(rx.view_of()[i], after_cr)\n            if action == 3 {\n"
                  "                dst.push_bytes(rx.view_range(0, i-1))\n",
                  "            let action: u8 = if rx.view_of()[i] == 10 { 3 } else { line_step(rx.view_of()[i], after_cr) }\n"
                  "            if action == 3 {\n                dst.push_bytes(rx.view_range(0, if after_cr { i-1 } else { i }))\n"),
        "rattle": (RATTLE + "message.rs", "            match crate::line_table::step(b, after_cr) {\n",
                   "            match if b == 10 { 3 } else { crate::line_table::step(b, after_cr) } {\n"),
    },
    # CVE-2025-43859. The two bytes after chunk data must be CR LF.
    "skip any two bytes after chunk data": {
        "csharp": (CS_SERVER, "if (afterChunk) await ReadLineBytes(0);",
                   "if (afterChunk) for (int skip = 0; skip < 2; skip++) { if (pos == end) await Fill(); pos++; }"),
        "blood": [
            (BLOOD + "server.blood", "        if bounded_line(peer, mut rx, mut scratch, until, 0, .None)? != 0 { return 400 }\n",
                  "        while rx.len() < 2 { if receive(peer, mut rx, until)? == 0 { return 400 } }\n        rx.consume(2)\n"),
            (BLOOD + "idle.blood",
                  "        let ended = held_line(peer, mut rx, mut upload.cursor.scratch, 0)?\n        if ended is .None { return .None }\n"
                  "        if ended != .Some(0) { return .Some(400) }\n",
                  "        if rx.len() < 2 { return .None }\n        rx.consume(2)\n"),
            (BLOOD + "request_body.blood",
                  "            if cursor.after_data && bounded_line(peer, mut rx, mut cursor.scratch, until, 0, .None)? != 0 { return .Failed }\n",
                  "            if cursor.after_data {\n                while rx.len() < 2 { if receive(peer, mut rx, until)? == 0 { return .Failed } }\n"
                  "                rx.consume(2)\n            }\n")],
        "rattle": (RATTLE + "message.rs", "        if self.after_data && !line(reader, &mut self.raw, 2)? { return None; }\n",
                   "        if self.after_data { for _ in 0..2 { if reader.fill_buf().ok()?.is_empty() { return None; } reader.consume(1); } }\n"),
    },
    # CVE-2022-32213. chunked must be the last coding, and come once.
    "ignore the codings after chunked": {
        "csharp": (CS + "TransferChain.cs", "state=CodingTable.Step(state,chunk?1:0);", "if (state!=2) state=CodingTable.Step(state,chunk?1:0);"),
        "blood": (BLOOD + "codings.blood", "                msg.coding = coding_step(msg.coding, if chunk { 1 } else { 0 })\n                if !chunk { msg.unsupported = true }\n",
                  "                if msg.coding != 2 {\n                    msg.coding = coding_step(msg.coding, if chunk { 1 } else { 0 })\n"
                  "                    if !chunk { msg.unsupported = true }\n                }\n"),
        "rattle": (RATTLE + "codings.rs", "                    self.state = crate::coding_table::step(self.state, chunk);\n                    self.unsupported |= !chunk;\n",
                   "                    if self.state != 2 {\n                        self.state = crate::coding_table::step(self.state, chunk);\n"
                   "                        self.unsupported |= !chunk;\n                    }\n"),
    },
    # CVE-2022-32215. A line that starts with a space or a tab is refused, not folded or trimmed.
    "accept a field line that starts with a space": {
        "csharp": (CS_SERVER, "var raw = await RequestLine(false);\n", "var raw = (await RequestLine(false)).TrimStart(\" \\t\"u8);\n"),
        "blood": (BLOOD + "server.blood", "        if !trailer {\n            // RFC 9110 §8.6 lets a server accept equal lengths",
                  "        while buf.len() > 0 && whitespace(buf.view_of()[0]) { buf.consume(1) }\n"
                  "        if !trailer {\n            // RFC 9110 §8.6 lets a server accept equal lengths"),
        "rattle": (RATTLE + "message.rs", "        let colon = raw.iter().position(|&c| c == b':')?;\n",
                   "        let mut raw = raw; while !raw.is_empty() && (raw[0] == 32 || raw[0] == 9) { raw = &raw[1..]; }\n        let colon = raw.iter().position(|&c| c == b':')?;\n"),
    },
    # CVE-2023-46589. A chunked body ends at the empty line after the trailers, not at the last chunk size.
    "finish a body at the last chunk size": {
        "csharp": (CS_SERVER, "payloadEnd = await ReadTrailers();", "payloadEnd = [];"),
        "blood": [
            (BLOOD + "server.blood", "            if n == 0 { return fields(Buffered { protocol: \"\" }, peer, mut rx, mut req, true, until, .None)? }\n",
                  "            if n == 0 { req.ready = true; return 0 }\n"),
            (BLOOD + "idle.blood", "        upload.cursor.complete = true\n        judged = 0\n",
                  "        req.ready = true\n        return .Some(0)\n"),
            (BLOOD + "request_body.blood",
                  "                cursor.error = fields(Buffered { protocol: \"\" }, peer, mut rx, mut tail, true, until, .None)?\n",
                  "                cursor.error = 0\n")],
        "rattle": (RATTLE + "request_body.rs",
                   "                let fields = message::read_trailers(source, &mut self.chunks.over_fields).ok_or(io::ErrorKind::InvalidData)?;\n",
                   "                let fields: Fields = Vec::new();\n"),
    },
    # One Transfer-Encoding line only, as in Go and nginx (#88, CVE-2024-1135).
    "accept a second Transfer-Encoding line": {
        "csharp": (CS_SERVER, "                            if (coded) throw new InvalidDataException();\n",
                   "                            if (coded && value.Length > 99) throw new InvalidDataException();\n"),
        "blood": (BLOOD + "server.blood", "    if same(name, \"transfer-encoding\") { return 8 }\n", ""),
        "rattle": (RATTLE + "message.rs", "                if coded { return None; }\n", ""),
    },
    # No empty list element in Transfer-Encoding (#88).
    "accept an empty Transfer-Encoding element": {
        "csharp": (CS_SERVER, "            if (value[range].Trim(\" \\t\").IsEmpty) throw new InvalidDataException();\n",
                   "            if (value[range].Length > 99) throw new InvalidDataException();\n"),
        "blood": (BLOOD + "server.blood", "            if empty_coding(buf.view_of()) { return 400 }\n", ""),
        "rattle": (RATTLE + "message.rs", "                if value.split(|&c| c == b',').any(|item| trim(item).is_empty()) {\n",
                   "                if false && value.split(|&c| c == b',').any(|item| trim(item).is_empty()) {\n"),
    },
    # A request may not carry a chunk extension (#74, CVE-2025-55315).
    "accept a well-formed chunk extension": {
        "csharp": (CS_SERVER, "            if (servingRequest)\n", "            if (servingRequest && line.Length > 9999)\n"),
        "blood": (BLOOD + "request_body.blood",
                  "        if !((c >= 48 && c <= 57) || (c >= 65 && c <= 70) || (c >= 97 && c <= 102)) { return false }\n",
                  "        if !((c >= 48 && c <= 57) || (c >= 65 && c <= 70) || (c >= 97 && c <= 102)) { return true }\n"),
        "rattle": (RATTLE + "message.rs", "        if self.plain && !self.raw.iter().all(u8::is_ascii_hexdigit) { return None; }\n", ""),
    },
    # A request with a repeated Content-Length is refused, also when the values agree (#104).
    # C# and Rattle use the list case here and the second line below.
    # Blood's once_bit control now reaches the repeated line. Its decimal
    # reader rejects a comma independently.
    "accept a repeated Content-Length": {
        "csharp": (CS_SERVER, CS_COUNT,
                   f"length = Count({CS_TEXT}.Split(',')[0]);"),
        "blood": (BLOOD + "server.blood", "    if same(name, \"content-length\") { return 1 }\n", ""),
        "rattle": (RATTLE + "message.rs", "                if canonical.is_some() || value.is_empty()",
                   "                let value = &value[..value.iter().position(|&c| c == b',').unwrap_or(value.len())];\n"
                   "                if canonical.is_some() || value.is_empty()"),
    },
    "accept the same length twice": {
        "csharp": (CS_SERVER, "                            if (length >= 0) throw new InvalidDataException();\n", ""),
        "rattle": (RATTLE + "message.rs", "if canonical.is_some() || value.is_empty()", "if value.is_empty()"),
    },
    # A field section past 100 lines or 64 KiB gets 431, not 400 (#109). Blood and
    # Rattle read a head and a trailer section with one function. C# has two.
    "answer 400 for too many field lines": {
        "csharp": (CS_SERVER, "if (count >= Limits.Fields) throw new Rejection(431);", "if (count >= Limits.Fields) throw new InvalidDataException();"),
        "blood": (BLOOD + "server.blood", "        if count == MAX_FIELDS { return 431 }\n", "        if count == MAX_FIELDS { return 400 }\n"),
        "rattle": (RATTLE + "message.rs", "        if count >= MAX_FIELDS {\n            *over = true;\n", "        if count >= MAX_FIELDS {\n"),
    },
    "answer 400 for a field section past 64 KiB": {
        "csharp": (CS_SERVER, "if (budget < 0) throw new Rejection(431);", "if (budget < 0) throw new InvalidDataException();"),
        "blood": (BLOOD + "server.blood", "        if buf.len()+2 > budget { return 431 }\n", "        if buf.len()+2 > budget { return 400 }\n"),
        "rattle": (RATTLE + "message.rs", "        if raw.len() + 2 > budget {\n            *over = true;\n", "        if raw.len() + 2 > budget {\n"),
    },
    "answer 400 for too many trailer lines": {
        "csharp": (CS + "Trailers.cs", "if (pending.Count>=Http11.Limits.Fields) throw new Rejection(431);",
                   "if (pending.Count>=Http11.Limits.Fields) throw new InvalidDataException();"),
    },
    "answer 400 for a trailer section past 64 KiB": {
        "csharp": (CS + "Trailers.cs", "if (budget<0) throw new Rejection(431);", "if (budget<0) throw new InvalidDataException();"),
    },
    # A 505 says why in a short text, the same in all three (#88).
    "send a 505 with no text": {
        "csharp": (CS + "ResponseBuffer.cs", "        output.Append(\"Content-Type: text/plain\\r\\nContent-Length: 18\\r\\n\\r\\n\"u8);\n"
                   "        if (!head) output.Append(\"HTTP/1.1 required\\n\"u8);\n",
                   "        output.Append(\"Content-Length: 0\\r\\n\\r\\n\"u8);\n"),
        "blood": (BLOOD + "application.blood", "                tx.push_str(\"Content-Type: text/plain\\r\\nContent-Length: 18\\r\\n\\r\\n\")\n"
                  "                if !req.head_only { tx.push_str(\"HTTP/1.1 required\\n\") }\n",
                  "                tx.push_str(\"Content-Length: 0\\r\\n\\r\\n\")\n"),
        "rattle": (RATTLE + "lib.rs", "{head}Connection: close\\r\\nContent-Type: text/plain\\r\\nContent-Length: 18\\r\\n\\r\\n{body}",
                   "{head}Connection: close\\r\\nContent-Length: 0\\r\\n\\r\\n"),
    },
    # No label of a host name may be empty (#107).
    "accept an empty host label": {
        "csharp": (CS + "Target.cs",
                   "            if (authority[0]=='.' || authority.AsSpan(0,end).Contains(\"..\",StringComparison.Ordinal)) return false;\n", ""),
        "blood": (BLOOD + "target.blood", "        if d[0] == 46 { return false }\n        let j: u64 = 1\n        while j < i {\n"
                  "            if d[j] == 46 && d[j-1] == 46 { return false }\n            j += 1\n        }\n", ""),
        "rattle": (RATTLE + "target.rs", "        if value.starts_with('.') || value[..end].contains(\"..\") {\n            return None;\n        }\n", ""),
    },
    # A request line past 8,192 bytes gets 414, or 501 when the method never ends (#133).
    "answer 400 for a long target": {
        "csharp": (CS_SERVER, "        return target.IsEmpty ? 400 : 414;\n", "        return 400;\n"),
        "blood": (BLOOD + "server.blood", "        if read == 400 { return overlong_status(rx.view_of()) }\n", ""),
        "rattle": (RATTLE + "lib.rs", "message::overlong_status(&line)", "\"400 Bad Request\""),
    },
    "answer 414 for a long method": {
        "csharp": (CS_SERVER, "if (method == line.Length) return 501;", "if (method == line.Length) return 414;"),
        "blood": (BLOOD + "server.blood", "if i == MAX_LINE_BYTES { return 501 }", "if i == MAX_LINE_BYTES { return 414 }"),
        "rattle": (RATTLE + "message.rs", "else { return \"501 Not Implemented\"; }", "else { return \"414 URI Too Long\"; }"),
    },
    # A comma in a credentials value may only separate name=value parameters (#130).
    # C# calls the check once for Authorization and once for Proxy-Authorization.
    "accept two credentials in one field": {
        "csharp": (CS_SERVER, "if (authorization || !OneCredential(value)) throw", "if (authorization) throw"),
        "blood": (BLOOD + "server.blood", "            if (single == 2 || single == 4) && !one_credential(buf.view_of()) { return 400 }\n", ""),
        "rattle": (RATTLE + "message.rs", "if *seen || !one_credential(value) { return None; }", "if *seen { return None; }"),
    },
    "ignore quotes in credentials": {
        "csharp": (CS_SERVER, "                    if (c == '\"') quoted = true;\n", ""),
        "blood": (BLOOD + "server.blood", "        if c == 34 { quoted = true }\n", ""),
        "rattle": (RATTLE + "message.rs", "                if c == b'\"' { quoted = true; }\n", ""),
    },
    # These predate #124 as C# builds. Blood and Rattle followed in #138. Each belongs to one checker.
    "let a lone CR end a line": {
        "csharp": (CS + "Wire.cs", 'default: throw new InvalidDataException("Invalid HTTP line");',
                   'default: if (afterCR == 1) { pos--; return count == 0 ? default : splitLine!.AsMemory(0, count); } '
                   'throw new InvalidDataException("Invalid HTTP line");'),
        "blood": (BLOOD + "server.blood",
                  "            if action == 2 { after_cr = true }\n",
                  "            if action == 0 && after_cr {\n"
                  "                dst.push_bytes(rx.view_range(0, i-1))\n"
                  "                rx.consume(i)\n"
                  "                return 0\n"
                  "            }\n"
                  "            if action == 2 { after_cr = true }\n"),
        "rattle": (RATTLE + "message.rs",
                   "                3 => { complete = true; break; }\n",
                   "                3 => { complete = true; break; }\n"
                   "                0 if after_cr => { used -= 1; complete = true; break; }\n"),
    },
    "put no limit on the size of a trailer section": {
        "csharp": (CS + "Trailers.cs", "            if (budget<0) throw new Rejection(431);\n", ""),
        "blood": (BLOOD + "server.blood",
                  "        if buf.len()+2 > budget { return 431 }\n",
                  "        if trailer { budget = MAX_SECTION_BYTES }\n"
                  "        if buf.len()+2 > budget { return 431 }\n"),
        "rattle": (RATTLE + "message.rs",
                   "fields(reader, SECTION, over, None, false,",
                   "fields(reader, usize::MAX, over, None, false,"),
    },
    "put no limit on the number of trailer lines": {
        "csharp": (CS + "Trailers.cs", "            if (pending.Count>=Http11.Limits.Fields) throw new Rejection(431);\n", ""),
        "blood": (BLOOD + "server.blood",
                  "    for count in 0..(MAX_FIELDS+1) {\n",
                  "    for line_number in 0..1000000 {\n"
                  "        let count = if trailer { 0 } else { line_number }\n"),
        "rattle": (RATTLE + "message.rs",
                   "        if count >= MAX_FIELDS {\n",
                   "        if false && count >= MAX_FIELDS {\n"),
    },
    "skip a chunk extension without reading it": {
        "csharp": (CS_SERVER, "            if (servingRequest)\n",
                   "            if (servingRequest && line.Length > 9999)\n            { }\n"
                   "            if (line.Span.IndexOf((byte)';') is var cut and >= 0) line = line[..cut];\n            if (servingRequest && line.Length > 9999)\n"),
        "blood": [
            (BLOOD + "idle.blood",
                  "        let .Some(size) = charge_chunk(upload.cursor.scratch,",
                  "        let cut: u64 = 0\n"
                  "        while cut < upload.cursor.scratch.len() && upload.cursor.scratch.view_of()[cut] != 59 { cut += 1 }\n"
                  "        upload.cursor.scratch.truncate(cut)\n"
                  "        let .Some(size) = charge_chunk(upload.cursor.scratch,"),
            (BLOOD + "request_body.blood",
                  "    charge_chunk(scratch, mut overhead)\n",
                  "    let cut: u64 = 0\n"
                  "    while cut < scratch.len() && scratch.view_of()[cut] != 59 { cut += 1 }\n"
                  "    scratch.truncate(cut)\n"
                  "    charge_chunk(scratch, mut overhead)\n")],
        "rattle": (RATTLE + "message.rs",
                   "        if self.plain && !self.raw.iter()",
                   "        if let Some(cut) = self.raw.iter().position(|&c| c == b';') { self.raw.truncate(cut); }\n"
                   "        if self.plain && !self.raw.iter()"),
    },
    "let chunked override an earlier length": {
        "csharp": (CS_SERVER, "                            chain.Push(value);\n", "                            chain.Push(value); length = -1;\n"),
        "blood": (BLOOD + "request.blood",
                  "        if !coding_line(value, mut req, false) { return 400 }\n",
                  "        if !coding_line(value, mut req, false) { return 400 }\n"
                  "        req.sized = false\n"
                  "        req.length = 0\n"),
        "rattle": (RATTLE + "message.rs",
                   "                coding.push(value)?\n",
                   "                coding.push(value)?;\n"
                   "                canonical = None;\n"),
    },
    "keep the connection after a refused request": {
        "csharp": (CS_SERVER, "await WriteError(ex is Rejection r ? r.Status : 400);\n                return;\n",
                   "await WriteError(ex is Rejection r ? r.Status : 400);\n                continue;\n"),
        "blood": (BLOOD + "application.blood",
                  "        if status != 0 || req.close { return }\n",
                  "        if req.close { return }\n"),
        "rattle": (RATTLE + "lib.rs",
                   '                    let status = cursor.failure().unwrap_or("400 Bad Request");\n'
                   "                    return self.reject(reader.get_mut(), status);\n",
                   '                    let status = cursor.failure().unwrap_or("400 Bad Request");\n'
                   "                    self.reject(reader.get_mut(), status)?;\n"
                   "                    continue;\n"),
    },
    "answer an unused body that was cut short": {
        "csharp": (CS_SERVER, "catch (EndOfStreamException ex) when (!committed)\n",
                   "catch (EndOfStreamException) when (handling == BodyHandling.Buffer) { trailers = []; }\n"
                   "                catch (EndOfStreamException ex) when (!committed)\n"),
        "blood": [
            (BLOOD + "server.blood",
                  "            if rx.len() == 0 && receive(peer, mut rx, until)? == 0 { return 400 }\n",
                  "            if rx.len() == 0 && receive(peer, mut rx, until)? == 0 { return 0 }\n"),
            (BLOOD + "idle.blood", "            .Some(.End) => return .Some(400),\n", "            .Some(.End) => return .Some(0),\n"),
            (BLOOD + "request_body.blood",
                  "        if rx.len() == 0 && receive(peer, mut rx, until)? == 0 { return .Failed }\n",
                  "        if rx.len() == 0 && receive(peer, mut rx, until)? == 0 { cursor.error = 0; cursor.complete = true; return .End([]) }\n")],
        "rattle": (RATTLE + "request_body.rs",
                   "        if n == 0 { return Err(io::ErrorKind::UnexpectedEof.into()); }\n        accept(",
                   "        if n == 0 { self.trailers = Some(Vec::new()); self.failed = false; return Ok(0); }\n        accept("),
    },
    "ignore spaces inside Content-Length": {
        "csharp": (CS_SERVER, CS_COUNT,
                   f'length = Count({CS_TEXT}.Replace(" ", ""));'),
        "blood": (BLOOD + "request.blood",
                  "        for b in value {\n            if b < 48 || b > 57 { return 400 }\n",
                  "        for b in value {\n            if b == 32 { continue }\n"
                  "            if b < 48 || b > 57 { return 400 }\n"),
        "rattle": (RATTLE + "message.rs",
                   "                if canonical.is_some() || value.is_empty()",
                   "                let value = value.iter().copied().filter(|&c| c != b' ').collect::<Vec<u8>>().leak();\n"
                   "                if canonical.is_some() || value.is_empty()"),
    },
    "let a chunk size wrap at 32 bits": {
        "csharp": (CS_SERVER, "if (!Utf8Parser.TryParse(s, out uint n, out int i, 'X') || n > Limit) throw new Rejection(413);",
                   "uint n; if (!Utf8Parser.TryParse(s, out ulong wide, out int i, 'X') || (n = (uint)wide) > Limit) throw new Rejection(413);"),
        "blood": (BLOOD + "request.blood",
                  "        if n <= MAX_BODY_BYTES { n = 16*n + digit.to_u64() }\n",
                  "        n = (16*n + digit.to_u64()) % 4294967296\n"),
        "rattle": (RATTLE + "extensions.rs",
                   "    let Some(n) = number(&s[..i], 16) else { return Some(usize::MAX); };\n",
                   "    let n = s[..i].iter().fold(0u32, |n, &c| (n << 4) | (c as char).to_digit(16).unwrap()) as usize;\n"),
    },
    "skip every empty line before a request": {
        "csharp": (CS_SERVER, "                if (line.IsEmpty)\n", "                while (line.IsEmpty)\n"),
        "blood": (BLOOD + "server.blood",
                  "        if buf.len() == 0 {\n"
                  "            budget -= 2\n",
                  "        while buf.len() == 0 {\n"
                  "            budget -= 2\n"),
        "rattle": (RATTLE + "lib.rs",
                   "            if first == Some(true) && line.is_empty() {\n",
                   "            while first == Some(true) && line.is_empty() {\n"),
    },
    "skip no empty line before a request": {
        "csharp": (CS_SERVER, "                if (line.IsEmpty)\n", "                if (line.IsEmpty && line.Length > 0)\n"),
        "blood": (BLOOD + "server.blood",
                  "        if buf.len() == 0 {\n"
                  "            budget -= 2\n",
                  "        if false && buf.len() == 0 {\n"
                  "            budget -= 2\n"),
        "rattle": (RATTLE + "lib.rs",
                   "            if first == Some(true) && line.is_empty() {\n",
                   "            if false && line.is_empty() {\n"),
    },
    "accept two Authorization fields": {
        "csharp": (CS_SERVER, "if (authorization || !OneCredential(value)) throw", "if (authorization && value.Length > 9999 || !OneCredential(value)) throw"),
        "blood": (BLOOD + "server.blood",
                  "                if once / single % 2 == 1 { return 400 }\n"
                  "                once += single\n",
                  "                if once / single % 2 == 1 { if single != 2 { return 400 } } else { once += single }\n"),
        "rattle": (RATTLE + "message.rs",
                   "if *seen || !one_credential(value) { return None; }",
                   'if (*seen && key != "authorization") || !one_credential(value) { return None; }'),
    },
    "keep an HTTP/1.0 connection open": {
        "csharp": (CS_SERVER, " || used + 1 >= options.MaxRequests || legacy;", " || used + 1 >= options.MaxRequests;"),
        "blood": (BLOOD + "server.blood",
                  "            if req.connect { return 400 }\n"
                  "            req.close = true\n",
                  "            if req.connect { return 400 }\n"),
        "rattle": (RATTLE + "message.rs",
                   "close: close || mode == Mode::Eof || (legacy && !matches!(role, Role::Handoff)),",
                   "close: close || mode == Mode::Eof,"),
    },
    "send 100 Continue to HTTP/1.0": {
        "csharp": (CS_SERVER, "                            if (!legacy) expectations.Push(value);\n", "                            expectations.Push(value);\n"),
        "blood": (BLOOD + "server.blood",
                  '    if same(name, "expect") || same(name, "upgrade")',
                  '    if same(name, "upgrade")'),
        "rattle": (RATTLE + "message.rs",
                   '"expect" if response_to.is_none() && !legacy =>',
                   '"expect" if response_to.is_none() =>'),
    },
    "refuse a field name of one letter": {
        "csharp": (CS_SERVER, "        if (k < 1) throw new InvalidDataException();", "        if (k < 2) throw new InvalidDataException();"),
        "blood": (BLOOD + "request.blood",
                  "    if i == 0 || i == d.len || d[i] != 58 { return 400 }\n",
                  "    if i < 2 || i == d.len || d[i] != 58 { return 400 }\n"),
        "rattle": (RATTLE + "message.rs",
                   "        if colon == 0 || ",
                   "        if colon < 2 || "),
    },
    "put a body in an error reply": {
        "csharp": (CS + "ResponseBuffer.cs", 'output.Append("Content-Length: 0\\r\\n\\r\\n"u8);', 'output.Append("Content-Length: 3\\r\\n\\r\\nbad"u8);'),
        "blood": (BLOOD + "application.blood",
                  '            } else { tx.push_str("Content-Length: 0\\r\\n\\r\\n") }\n',
                  '            } else { tx.push_str("Content-Length: 3\\r\\n\\r\\nbad") }\n'),
        "rattle": (RATTLE + "date.rs",
                   '    let head = format!("{}Connection: close\\r\\nContent-Length: 0\\r\\n\\r\\n", start(status)?);\n',
                   '    let head = format!("{}Connection: close\\r\\nContent-Length: 3\\r\\n\\r\\nbad", start(status)?);\n'),
    },
}


class Copy:
    """One private copy of a language's library and a program. Builds in it are incremental."""

    def __init__(self, language, table=BUILDS):
        self.language = language
        self.parts, self.steps, command = table[language]
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "http11"
        for part in self.parts:
            shutil.copytree(ROOT / part, self.root / part, ignore=shutil.ignore_patterns("bin", "obj", ".blood", "bazel-*", "hello", "checks" if language == "blood" else ""))
        for part in ROOT.glob("Directory.*"):
            shutil.copy(part, self.root)
        if language == "blood":
            (self.root / "workspace.blood").write_text('Workspace { members: ["%s", "%s"] }\n' % tuple(self.parts))
        self.command = [str(self.root / part) if "/" in part else part for part in command]

    def build(self, rule=None, edit=None):
        """Build the copy with this rule removed, or unchanged, and return the program's command."""
        originals = {}
        if rule:
            edits = edit or EDITS[rule][self.language]
            for file, old, new in edits if isinstance(edits, list) else [edits]:
                text = (self.root / file).read_text()
                originals.setdefault(file, text)
                assert text.count(old) == 1, f"{self.language}, {rule}: the original text moved"
                (self.root / file).write_text(text.replace(old, new))
        built = Path(self.command[-1])
        built.unlink(missing_ok=True)
        try:
            for step, folder in self.steps:
                done = subprocess.run(step, cwd=self.root / folder, text=True, capture_output=True, timeout=600)
                if done.returncode:
                    raise RuntimeError(f"{self.language}, {rule}: {' '.join(step[:2])} failed\n" + done.stdout[-3000:] + done.stderr[-3000:])
        finally:
            for file, text in originals.items():
                (self.root / file).write_text(text)
        assert built.is_file(), f"{self.language}, {rule}: the altered build would not be tested"
        return self.command

    def close(self):
        self.tmp.cleanup()


def builds(language, rules, table=BUILDS, edits=None):
    """Yield (rule, command) for the unchanged copy, with rule None, and then for each altered build.

    `edits` maps a rule to its (file, original text, altered text) in this language, or to a list of them. The default is EDITS."""
    copy = Copy(language, table)
    try:
        for rule in [None, *rules]:
            yield rule, copy.build(rule, edits and edits.get(rule))
    finally:
        copy.close()


@contextlib.contextmanager
def swapped(table, language, value):
    """Point a test's table of server commands at another build for a while."""
    original = table[language]
    table[language] = value
    try:
        yield
    finally:
        table[language] = original


def selection(arguments, rows):
    """Split command line words into languages and rule names. No word of a kind selects all of that kind."""
    languages = [word for word in arguments if word in BUILDS]
    rules = [word for word in arguments if word not in BUILDS]
    unknown = [rule for rule in rules if rule not in rows]
    assert not unknown, f"unknown: {unknown}"
    return languages or list(BUILDS), rules or list(rows)
