"""Collect the complete-method sizes from the actual server on three length spellings."""
import csv
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from ..decimal.codegen import methods
from ..decimal.server import configure, run


def measure(root):
    configure()
    run.PORT = 19687
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "method", "tier", "bytes"])
    for build in ("before", "after"):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "jit.txt"
            env = dict(os.environ, DOTNET_TieredCompilation="0", DOTNET_JitDisasm="Wire:* *MoveNext*",
                       DOTNET_JitStdOutFile=str(path))
            with run.server(["dotnet", root / build / "csharp/Example.dll", str(run.PORT)], run.PORT, env=env):
                for case in ("fixed", "medium", "padded", "echo"):
                    run.drive(case, 2)
            text = path.read_text()
            rows = list(methods(text))
            has_state_machine = any(name == "Session.MoveNext" for name, _, _ in rows)
            for name, size in re.findall(r"^; Assembly listing for method Wire:(Session|Packed(?:Digit)?)\(.* \(FullOpts\)$"
                                         r"[\s\S]*?^; Total bytes of code (\d+)$", text, re.M):
                # With generated state machines, Session just starts MoveNext.
                if name == "Session" and has_state_machine:
                    continue
                rows.append((name, "FullOpts", int(size)))
            names = {name for name, _, _ in rows}
            if len(names & {"Session.MoveNext", "Session"}) != 1:
                raise ValueError("expected the state machine or the runtime async session", rows)
            required = {"Field", "Count[byte]", "LongOrEmptyLength[byte]"}
            if build == "after":
                required |= {"Packed", "Count"}
            if not required.issubset(names):
                raise ValueError(rows)
            writer.writerows([build, *row] for row in rows)


if __name__ == "__main__":
    measure(Path(sys.argv[1]).resolve())
