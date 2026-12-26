"""Summarize FullOpts code sizes for exercised methods, never on timed samples."""
import csv
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

METHODS = {
    "client": ("Head", "Line", "Status", "CompleteClientReplyAsync"),
    "upload": ("ExchangeAsync", "WriteSourceAsync", "FrameChunk"),
    "server": ("Session", "DispatchAsync"),
}


def listing(file, role, build):
    found = {}
    for method in file.read_text().split("; Assembly listing for method ")[1:]:
        header = method.splitlines()[0]
        for name in METHODS[role]:
            if not (header.startswith(f"Wire+<{name}>") or (name == "Status" and header.startswith("Wire:Status(")) or
                    (name == "FrameChunk" and header.startswith("Wire:<WriteSourceAsync>g__FrameChunk"))):
                continue
            size = re.search(r"; Total bytes of code (\d+)", method)
            if not size or "(FullOpts)" not in header or name in found:
                raise ValueError(header)
            found[name] = int(size[1]), method.count("System.Array:ConvertAll[")
    for name in METHODS[role]:
        if name == "Line" and build == "both" and name not in found:
            yield role, build, name, "absent", 0
        else:
            yield role, build, name, *found[name]


def main(root):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["role", "build", "method", "code_bytes", "convert_all_calls"])
    with TemporaryDirectory() as tmp:
        for role, candidate in (("client", "both"), ("server", "borrow"), ("upload", "upload")):
            for build in (("before", candidate, "direct") if role == "server" else ("before", candidate)):
                path = Path(tmp) / f"{role}-{build}.txt"
                env = dict(os.environ, DOTNET_TieredCompilation="0", DOTNET_JitDisasm="Wire:* *MoveNext*",
                           DOTNET_JitStdOutFile=str(path))
                subprocess.run(["dotnet", root / build / "Meter.dll", role], env=env,
                               input=b"\n" * 20, stdout=subprocess.DEVNULL, check=True)
                writer.writerows(listing(path, role, build))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
