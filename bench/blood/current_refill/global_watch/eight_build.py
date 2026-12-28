"""Build stock Blood, the handover C# host and the armed listener outside the checkout."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from . import armed_move
from ..spacing import BASE, ROOT

CS = "tests/server/admission/handover/comparison/csharp"


def build(out):
    out = out.resolve()
    out.mkdir()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        sources = subprocess.check_output(["git", "archive", BASE, "global.json", "Directory.Build.props",
                                           "src/csharp", CS,
                                           "*.blood", "src/blood", "examples/blood"], cwd=ROOT)
        subprocess.run(["tar", "-xC", root], input=sources, check=True)
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                        "-p:UseSharedCompilation=false", "-p:PathMap=" + tmp + "=/_/", "-o", out / "csharp"],
                       cwd=root / CS, check=True)
        db = root / "db"
        db.mkdir()
        for args in (["check"], ["lint"], ["build", "-o", out / "blood"]):
            subprocess.run(["blood", "--db", db, *args], cwd=root / "examples/blood", check=True)
    armed_move.compile_host(out / "armed")
    for path in sorted(out.rglob("*")):
        if path.is_file():
            print(sha256(path.read_bytes()).hexdigest(), path.relative_to(out))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    build(parser.parse_args().out)
