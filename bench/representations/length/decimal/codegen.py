"""Capture optimized method sizes in the actual server, without retaining JIT listings."""
import argparse
import csv
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from .server import configure, run


def methods(text):
    for block in text.split("; Assembly listing for method ")[1:]:
        header = block.splitlines()[0]
        match = re.match(r"Wire(?:\+<Session>d__\d+:(MoveNext)|:(Field|Count|LongOrEmptyLength)(\[byte\]|\[char\])?)\(", header)
        if not match:
            continue
        tier = header.rsplit(" (", 1)[-1].rstrip(")")
        size = re.search(r"; Total bytes of code (\d+)", block)
        if tier not in ("FullOpts", "Tier1", "Tier1-OSR") or not size:
            continue
        move, method, kind = match.groups()
        name = "Session.MoveNext" if move else method + (kind or "")
        if method == "Field" and "HeaderProjection" not in header:
            continue
        yield name, tier, int(size[1])


def measure(root):
    configure()
    run.PORT = 19687
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "method", "tier", "bytes"])
    for build in ("before", "after"):
        command = ["dotnet", root / build / "csharp/Example.dll", str(run.PORT)]
        for tier in ("0", "1"):
            with TemporaryDirectory() as directory:
                path = Path(directory) / "jit.txt"
                env = dict(os.environ, DOTNET_TieredCompilation=tier, DOTNET_JitDisasm="Wire:* *MoveNext*",
                           DOTNET_JitStdOutFile=str(path))
                with run.server(command, run.PORT, env=env):
                    cases = ("fixed", "padded", "echo")
                    if tier == "1":
                        cases = cases * 2 + ("fixed", "echo")
                    for case in cases:
                        run.drive(case, 64 if tier == "1" else 2)
                rows = list(methods(path.read_text()))
                if tier == "0":
                    expected = {"Session.MoveNext", "Field", "Count"} if build == "before" else {
                        "Session.MoveNext", "Field", "Count[byte]", "LongOrEmptyLength[byte]"}
                    assert expected == {row[0] for row in rows}
                writer.writerows([build, *row] for row in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    if not __debug__:
        parser.error("enable assertions")
    measure(parser.parse_args().output)
