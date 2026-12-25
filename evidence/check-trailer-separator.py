"""Rebuild isolated writers with the same single-byte change as the Lean control."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.interop import server
from tests.library.handlers import APPS
from tests.library.response_trailers import check, DeclarationMismatch


def replace(path, separator):
    original = path.read_text()
    if original.count(separator) != 1:
        raise ValueError(f"Expected exactly one declaration separator in {path}")
    path.write_text(original.replace(separator, separator.replace('", "', '"; "')))


def build(work, language):
    extensions = {".cs", ".csproj"} if language == "csharp" else {".blood"}
    for directory in (f"src/{language}", f"tests/library/{language}"):
        (work / directory).mkdir(parents=True)
        for src in (ROOT / directory).iterdir():
            if src.is_file() and src.suffix in extensions:
                shutil.copy(src, work / directory)
    app = work / "tests/library" / language
    if language == "csharp":
        shutil.copy(ROOT / "global.json", work)
        project = Path("src/csharp/Http11/Http11.csproj")
        (work / project.parent).mkdir()
        shutil.copy(ROOT / project, work / project)
        replace(work / "src/csharp/Application.cs", 'declaration.Append(", "u8)')
        subprocess.run(["dotnet", "build", "-c", "Release"], cwd=app, check=True)
        return ["dotnet", str(app / "bin/Release/net11.0/Checks.dll")]
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    replace(work / "src/blood/application.blood", 'names.push_str(", ")')
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True)
    return [str(app / "checks")]


def experiment(language, command):
    _, port = APPS[language]
    address = ("127.0.0.1", port)
    with server(command + [str(port)], port):
        # A single name uses no separator. Every other check, including
        # the next response, must still pass with two distinct names.
        check(address)
        try:
            check(address, metadata=b"X-Field: X-A\r\nX-Field: X-B\r\n",
                  fields=[(b"X-A", b"end"), (b"X-B", b"end")])
        except DeclarationMismatch as error:
            if error.args != (b"Trailer: X-A, X-B", b"Trailer: X-A; X-B"):
                raise
            print(language, "preserved content, trailers and successor but failed name recovery")
        else:
            raise AssertionError(f"{language} control escaped the declaration check")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rattle", type=Path, help="also test an isolated native handler_checks separator mutant")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O for wire assertions")
    for language in ("csharp", "blood"):
        with tempfile.TemporaryDirectory() as tmp:
            experiment(language, build(Path(tmp), language))
    if args.rattle:
        executable = args.rattle.resolve()
        if executable.read_bytes() != executable.with_suffix(".verdict").read_bytes():
            raise ValueError("Native control differs from its verdict")
        experiment("rattle", [str(executable)])
