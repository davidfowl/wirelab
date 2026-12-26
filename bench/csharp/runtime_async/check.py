"""Check that the shipped async methods are runtime async and that proofs read those bodies."""
import json
from pathlib import Path
import subprocess
from uuid import UUID

from .build import LIBRARY, OUTPUT, ROOT

INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"
METHODS = ("Session", "Head", "AcceptSwitch", "RequestLine", "ReadRequestAsync",
           "SendAsync", "ProduceAsync", "ReadClientReplyAsync", "PipelineAsync",
           "SwitchAsync", "HandoffAsync")
PROOF_ARGS = {"Session": [], "Head": ["ordinary"], "AcceptSwitch": ["switch"]}


def inspect(*args, reject=None):
    result = subprocess.run(["dotnet", INSPECT, *args], capture_output=True, timeout=30)
    if reject:
        if result.returncode != 2 or result.stdout or reject not in result.stderr:
            raise ValueError(f"expected rejection for {args}: {result.stderr[:200]}")
    elif result.returncode:
        raise ValueError(f"failed to inspect {args}: {result.stderr[:200]}")
    return result.stdout


def check(dll, name):
    data = json.loads(inspect("--async-body", name, dll))
    source, body = data["declaration"], data["body"]
    if ("rows" in data or not UUID(data["module"]).int or source["name"] != name
            or body["rows"][0]["start"] != 0 or body["roots"][0] != 0
            or body["rows"][-1]["end"] != len(bytes.fromhex(body["bytes"]))):
        raise ValueError(f"unexpected method metadata for {name}")
    if (data["layout"] != "runtime" or not source["flags"] & 0x2000
            or any(body[k] != source[k] for k in ("owner", "name", "token"))):
        raise ValueError(f"expected runtime body for {name}")
    proof = json.loads(inspect(*PROOF_ARGS.get(name, [name]), dll))
    if any(body[key] != proof[key] for key in ("rows", "bytes", "roots")):
        raise ValueError(f"diagnostic and proof disagree on {name}")


if __name__ == "__main__":
    inspect("--async-body", reject=b"supported async method")
    inspect("--async-body", "ReadFailed", "unused", reject=b"supported async method")
    for method in METHODS:
        check(ROOT / LIBRARY / OUTPUT, method)
    print(len(METHODS), "library methods are runtime async. Proofs read the same bodies.")
