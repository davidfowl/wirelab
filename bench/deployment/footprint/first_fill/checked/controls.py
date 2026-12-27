"""Check the Release JIT bridge against single edits of the inlined first read."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..edit import PIN, edit

CONTROLS = {
    "discard-ready": ("await ready;", "_ = ready;"),
    "omit-resume": ("waiting?.Resume();", ""),
    "early-return": ("if (pos < end)\n                {\n                    Arrive();",
                     "if (pos < end)\n                {\n                    return;"),
    "omit-eof": ("if (end == 0) throw new EndOfStreamException();", ""),
    "empty-as-ready": ("if (pos < end)", "if (pos <= end)"),
}


def builds(root):
    archive = subprocess.check_output(["git", "archive", PIN, "global.json",
                                       "Directory.Build.props", "src/csharp"])
    subprocess.run(["tar", "-x"], cwd=root, input=archive, check=True)
    server = root / "src/csharp/Server.cs"
    dlls = {}

    def build(name):
        out = root / name
        subprocess.run(["dotnet", "build", "src/csharp/Http11", "-c", "Release",
                        "--disable-build-servers", "--no-incremental", "-o", out, "-v:q"],
                       cwd=root, check=True)
        dlls[name] = out / "Http11.dll"

    build("stock")
    edit(root)
    build("inline")
    inline = server.read_text()
    for name, (before, after) in CONTROLS.items():
        if inline.count(before) != 1:
            raise ValueError(f"review {name} edit")
        server.write_text(inline.replace(before, after))
        build(name)
    return dlls


def main():
    from .bridge import validate

    with TemporaryDirectory() as temp:
        dlls = builds(Path(temp))
        validate(dlls["stock"], dlls["inline"])
        print("stock to inline accepted")
        for name in CONTROLS:
            try:
                validate(dlls["stock"], dlls[name])
            except ValueError as error:
                print(f"{name} rejected: {error}")
            else:
                raise ValueError(f"bridge accepted {name}")


if __name__ == "__main__":
    main()
