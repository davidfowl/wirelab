"""Inspect the real header loop during the untimed --check run."""
import csv
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from .build import BUILDS


def measure(root):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "method", "bytes"])
    for name in BUILDS:
        with TemporaryDirectory() as tmp:
            text = Path(tmp) / "listing.txt"
            env = dict(os.environ, DOTNET_TieredCompilation="0", DOTNET_PROCESSOR_COUNT="1",
                       DOTNET_JitDisasm="Wire:*", DOTNET_JitStdOutFile=str(text))
            subprocess.run(["dotnet", root / name / "Example.dll", "--check"], env=env,
                           check=True, stdout=subprocess.PIPE)
            sizes = {}
            for block in text.read_text().split("; Assembly listing for method Wire:")[1:]:
                header = block.splitlines()[0]
                method = header.partition("(")[0]
                if method in {"Session", "RequestLine", "ProtocolName", "IsLength", "TryBufferedLine",
                              "Field", "ReadLineBytes", "BufferedLength", "ReadMore"}:
                    match = re.search(r"^; Total bytes of code (\d+)", block, re.M)
                    if not match or "(FullOpts)" not in header or method in sizes:
                        raise ValueError(header)
                    sizes[method] = int(match[1])
            if not {"Session", "ProtocolName", "Field"}.issubset(sizes):
                raise ValueError(sizes)
            for method, size in sorted(sizes.items()):
                writer.writerow([name, method, size])


if __name__ == "__main__":
    measure(Path(sys.argv[1]).resolve())
