"""Check that the framing edge test rejects altered C# servers.

Each altered build must fail with the message its change should cause."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import framing_edges
from tests.library.consumers import EXAMPLES

SERVER = "src/csharp/Server.cs"
CHANGES = {
    "accept an empty host label": ("src/csharp/Target.cs",
        "            if (authority[0]=='.' || authority.AsSpan(0,end).Contains(\"..\",StringComparison.Ordinal)) return false;\n", "",
        "Host: .: status 200"),
    "accept two credentials in one field": (SERVER, "if (authorization || !OneCredential(value)) throw",
        "if (authorization) throw", "Authorization: Basic YTpi, Basic YTpj: status 200"),
    "ignore quotes in credentials": (SERVER, "                    if (c == '\"') quoted = true;\n", "",
        "status"),
    "answer 400 for a long target": (SERVER, "        return target.IsEmpty ? 400 : 414;\n",
        "        return 400;\n", "a request line of 8193 bytes: status 400"),
    "answer 414 for a long method": (SERVER, "        if (method == line.Length) return 501;\n",
        "        if (method == line.Length) return 414;\n", "a method of 9000 bytes: status 414"),
    "ignore spaces inside Content-Length": (SERVER, "length = Count(value);",
        "length = Count(value.Replace(\" \", \"\"));", "space inside Content-Length: status 200"),
    "let a chunk size wrap at 32 bits": (SERVER,
        "if (!Utf8Parser.TryParse(s, out uint n, out int i, 'X') || n > Limit) throw new Rejection(413);",
        "uint n; if (!Utf8Parser.TryParse(s, out ulong wide, out int i, 'X') || (n = (uint)wide) > Limit) throw new Rejection(413);",
        "chunk size that is 5 modulo 2^32: status 200"),
    "skip every empty line before a request": (SERVER, "                if (line.IsEmpty) line = await RequestLine(true);\n",
        "                while (line.IsEmpty) line = await RequestLine(true);\n", "two empty lines before the request: status 200"),
    "skip no empty line before a request": (SERVER, "                if (line.IsEmpty) line = await RequestLine(true);\n", "",
        "one empty line before the request: status 400"),
    "accept the same length twice": (SERVER, "                            if (length >= 0) throw new InvalidDataException();\n", "",
        "the same length on two lines: status 200"),
    "accept two Authorization fields": (SERVER, "                            if (authorization) throw new InvalidDataException();\n",
        "                            if (authorization) { }\n",
        "two Authorization fields: status 200"),
    "keep an HTTP/1.0 connection open": (SERVER, " || used + 1 >= options.MaxRequests || legacy;", " || used + 1 >= options.MaxRequests;",
        "HTTP/1.0"),
    "send 100 Continue to HTTP/1.0": (SERVER, "                            if (!legacy) expectations.Push(value);\n",
        "                            expectations.Push(value);\n", "HTTP/1.0 with Expect: 100-continue: 2 replies"),
    "refuse a field name of one letter": (SERVER, "        if (k < 1) throw new InvalidDataException();", "        if (k < 2) throw new InvalidDataException();",
        "a field name of one letter: status 400"),
    "put a body in an error reply": ("src/csharp/ResponseBuffer.cs",
        r'output.Append("Content-Length: 0\r\n\r\n"u8);',
        r'output.Append("Content-Length: 3\r\n\r\nbad"u8);',
        "the error reply has a body of 3 bytes"),
}


def run(root):
    done = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"],
                          cwd=root / "examples/csharp", text=True, capture_output=True, timeout=300)
    if done.returncode:
        raise RuntimeError(done.stdout + done.stderr)
    command, port = EXAMPLES["csharp"]
    moved = [str(root / part) if "/" in part else part for part in command]
    assert Path(moved[-1]).is_file() and moved != command, "the altered build would not be tested"
    EXAMPLES["csharp"] = moved, port
    try:
        framing_edges.check("csharp")
    except (AssertionError, OSError) as error:
        return str(error) or type(error).__name__
    finally:
        EXAMPLES["csharp"] = command, port


only = sys.argv[1:]
for change, edit in {"nothing": None, **CHANGES}.items():
    if only and change not in only:
        continue
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "http11"
        for part in ("src/csharp", "examples/csharp"):
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj"))
        for part in ROOT.glob("Directory.*"):
            shutil.copy(part, copy)
        if edit:
            file, old, new, expected = edit
            text = (copy / file).read_text()
            assert text.count(old) == 1, f"{change}: the original text moved"
            (copy / file).write_text(text.replace(old, new))
        error = run(copy)
        if not edit:
            assert error is None, error
            continue
        assert error and expected in error, f"{change}: {error}"
        print(f"caught {change}: {error}", flush=True)
