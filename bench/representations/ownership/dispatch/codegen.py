"""Exercise the same response writer with inline and delayed completions under FullOpts."""
import csv
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..codegen import listing


def main(root):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "method", "code_bytes"])
    with TemporaryDirectory() as tmp:
        for name in ("before", "after", "reuse"):
            path = Path(tmp) / f"{name}.txt"
            env = dict(os.environ, DOTNET_TieredCompilation="0", DOTNET_JitDisasm="*MoveNext*",
                       DOTNET_JitStdOutFile=str(path))
            subprocess.run(["dotnet", root / name / "suspended/Example.dll"], env=env,
                           stdout=subprocess.DEVNULL, check=True)
            for _, build, method, size, _ in listing(path, "server", name):
                writer.writerow([build, method, size])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
