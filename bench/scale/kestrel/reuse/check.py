"""Compare the compiled library's return, retained value and object identity with Lean."""
from pathlib import Path
import subprocess
import sys

from ..dated.build import compile_project

HERE = Path(__file__).parent
INPUTS = ("/", "a", "A", "ab", "aB", "/path?q=x", "/path?q=X", "example.org",
          "EXAMPLE.ORG", "example.net", "a"*63, "a"*64, "a"*63+"b", "a"*65, "b"*65)


def lines(*args):
    return subprocess.check_output(args, text=True, timeout=45).splitlines()


def check(folder):
    compile_project(HERE / "check", folder / "check")
    expected = lines("lean", "--run", HERE / "Previous.lean", *INPUTS)
    if len(expected) != (1 + len(INPUTS)) * len(INPUTS):
        raise ValueError("missing Lean samples")
    for name in ("shared", "target", "host"):
        for key in ("target", "host"):
            seen = lines("dotnet", folder / "check/Check.dll", folder / name / "Http11.dll", key, *INPUTS)
            differences = sum(x != y for x, y in zip(expected, seen, strict=True))
            print(name, key, len(seen), differences)
            if (differences > 0) != (name == key):
                raise ValueError("unexpected helper disagreement")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
