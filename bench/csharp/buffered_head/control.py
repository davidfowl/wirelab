"""Exercise existing split reads, suspension accounting and held callbacks."""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.csharp.dispatch import measure
from bench.csharp.jit_repeat.dispatch import validate
from bench.scale.kestrel.dated.report import require
from .build import ARM, digest, pins


def controls(root, arms=ARM):
    for arm in arms:
        binary = root / arm / "check/AllocationProbe.dll"
        library = digest(root / arm / "Http11.dll")
        require(digest(binary.with_name("Http11.dll")) == library, "probe library")
        with TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary"
            env = dict(os.environ, DOTNET_JitDisasmSummary="1", DOTNET_JitStdOutFile=str(summary))
            result = subprocess.run(["dotnet", binary, "--suspended-reads"], cwd=tmp, env=env,
                                    text=True, capture_output=True, timeout=90)
            lines = [s for s in (summary.read_text().splitlines() if summary.exists() else [])
                     if "JIT compiled Wire:RequestLine(" in s or "JIT compiled Wire:FinishLine(" in s]
        readings = list(csv.DictReader(io.StringIO(result.stdout)))
        outcome = result.stderr.splitlines()
        row = dict(arm=arm, library=library, check=digest(binary), status=result.returncode,
                   rows=readings, methods=lines, error=outcome[0] if outcome else "")
        print(json.dumps(row, separators=(",", ":")), flush=True)
        require((result.returncode != 0) == (arm == "dropped"), "suspension control")


def held(root):
    ids = pins(root)
    for arm in ARM[:2]:
        binary = root / arm / "check/AllocationProbe.dll"
        require(digest(binary.with_name("Http11.dll")) == ids[arm], "held library")
        hold = measure(binary, "single", "handler", "sync", 8, 2000)
        row = dict(arm=arm, ids=ids, check=digest(binary), hold=hold)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        validate(row, arm, pins(root))


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    if "--held" in sys.argv[2:]:
        held(root)
    else:
        controls(root, ("early",) if "--direct" in sys.argv[2:] else ARM)
