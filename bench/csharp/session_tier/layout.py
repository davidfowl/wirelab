"""Reject an optimization limited to an async kickoff stub."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from bench.csharp.early_tier.run import ARMS, digest
from bench.scale.kestrel.dated.report import require

AWAIT = "System.Runtime.CompilerServices.AsyncHelpers::"


def check(data, arm):
    body = data["body"]
    declaration = data["declaration"]
    require(data["layout"] == "runtime" and
            declaration["flags"] == (0x2000 if arm == "stock" else 0x2200), "runtime async flags")
    require(all(part["owner"] == "Wire" and part["name"] == "Session" for part in (declaration, body))
            and body["token"] == declaration["token"], "Session body")
    calls = [row["symbol"] or "" for row in body["rows"]]
    fills = calls.count("Wire::System.Threading.Tasks.ValueTask Fill()")
    lines = sum(s.startswith("Wire::") and s.endswith(" RequestLine(Boolean)") for s in calls)
    awaits = sum(s.startswith(AWAIT) for s in calls)
    require((fills, lines, awaits) == (2, 3, 11), "request loop")
    il = bytes.fromhex(body["bytes"])
    return dict(module=data["module"], declaration=declaration, layout=data["layout"],
                bytes=len(il), sha256=sha256(il).hexdigest(), fills=fills, lines=lines, awaits=awaits)


def inspect(root):
    rows = []
    for arm in ARMS:
        lib = root / arm / "Http11.dll"
        data = json.loads(subprocess.check_output(["dotnet", root / "reader/Inspect.dll", "--async-body",
                                                   "Session", lib], timeout=60))
        result = check(data, arm)
        rows.append(dict(arm=arm, library=digest(lib), **result))
    require(rows[0]["sha256"] == rows[1]["sha256"], "different Session bodies")
    return rows


if __name__ == "__main__":
    for row in inspect(Path(sys.argv[1]).resolve()):
        print(json.dumps(row, separators=(",", ":")))
