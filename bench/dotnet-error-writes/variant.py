"""Compare the shipping UTF-8 writer to the three pre-#176 calls from 12346ae."""
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def replace(file, old, new):
    source = file.read_text()
    if source.count(old) != 1:
        raise ValueError(f"expected one {old!r} in {file}")
    file.write_text(source.replace(old, new))


def prepare(root, utf8):
    root.mkdir()
    shutil.copy(ROOT / "global.json", root)
    lib = root / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    if not utf8:
        # Keep every other source identical. The "stock" label in the
        # historical measurements names the former string-writing behavior.
        replace(lib / "Application.cs", "WriteError(status)",
                r'Write(Start(status, true) + "Content-Length: 0\r\n\r\n")')
        replace(lib / "Server.cs", "WriteError(ex is Rejection r ? r.Status : 400)",
                r'Write(Start(ex is Rejection r ? r.Status : 400, true) + "Content-Length: 0\r\n\r\n")')
        replace(lib / "Server.cs", 'WriteVersionError(method == "HEAD")',
                r'''Write(Start(505, true) + "Content-Type: text/plain\r\nContent-Length: 18\r\n\r\n" +
                        (method == "HEAD" ? "" : "HTTP/1.1 required\n"))''')
    return lib / "Http11"
