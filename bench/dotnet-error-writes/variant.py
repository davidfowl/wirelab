"""Create a private .NET 11 source tree with just the error writer replaced."""
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def replace(file, old, new):
    source = file.read_text()
    if source.count(old) != 1:
        raise ValueError(f"expected one {old!r} in {file}")
    file.write_text(source.replace(old, new))


def prepare(root, candidate):
    root.mkdir()
    shutil.copy(ROOT / "global.json", root)
    lib = root / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    if candidate:
        replace(lib / "ResponseBuffer.cs", "internal struct ResponseBuffer",
                "internal partial struct ResponseBuffer")
        shutil.copy(HERE / "ErrorWriter.cs.in", lib / "Http11/ErrorWriter.cs")
        replace(lib / "Application.cs", r'Write(Start(status, true) + "Content-Length: 0\r\n\r\n")',
                "WriteError(status)")
        replace(lib / "Server.cs",
                r'Write(Start(ex is Rejection r ? r.Status : 400, true) + "Content-Length: 0\r\n\r\n")',
                "WriteError(ex is Rejection r ? r.Status : 400)")
        replace(lib / "Server.cs",
                r'''Write(Start(505, true) + "Content-Type: text/plain\r\nContent-Length: 18\r\n\r\n" +
                        (method == "HEAD" ? "" : "HTTP/1.1 required\n"))''',
                'WriteVersionError(method == "HEAD")')
    return lib / "Http11"
