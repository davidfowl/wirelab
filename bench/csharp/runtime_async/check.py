"""Keep experimental async bodies separate from the state-machine proofs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
from uuid import UUID

from .build import ARMS, LIBRARY, OUTPUT, ROOT

INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"
PUBLIC = LIBRARY / OUTPUT
DIRECT = Path("src/csharp/bin/Release/net11.0/Direct.dll")
COMMON = ("Session", "Head", "AcceptSwitch", "RequestLine", "ReadRequestAsync",
          "SendAsync", "ProduceAsync", "ReadClientReplyAsync", "PipelineAsync",
          "SwitchAsync", "HandoffAsync")
FIXTURE = ("RequestOnce", "Exchange", "Receive", "Duplex", "Send", "Upload")
PROOF_ARGS = {"Session": [], "Head": ["ordinary"], "AcceptSwitch": ["switch"]}


def inspect(tool, *args, reject=None):
    result = subprocess.run(["dotnet", tool, *args], capture_output=True, timeout=30)
    if reject:
        if result.returncode != 2 or result.stdout or reject not in result.stderr:
            raise ValueError(f"expected rejection for {args}: {result.stderr[:200]}")
    elif result.returncode:
        raise ValueError(f"failed to inspect {args}: {result.stderr[:200]}")
    return result.stdout


def check(tool, baseline, dll, name, runtime):
    data = json.loads(inspect(tool, "--async-body", name, dll))
    source, body = data["declaration"], data["body"]
    if ("rows" in data or not UUID(data["module"]).int or source["name"] != name
            or bool(source["flags"] & 0x2000) != runtime
            or body["rows"][0]["start"] != 0 or body["roots"][0] != 0
            or body["rows"][-1]["end"] != len(bytes.fromhex(body["bytes"]))):
        raise ValueError(f"unexpected method metadata for {name}")
    args = [*PROOF_ARGS.get(name, [name]), dll]
    if runtime:
        if data["layout"] != "runtime" or any(body[k] != source[k] for k in ("owner", "name", "token")):
            raise ValueError(f"expected runtime body for {name}")
        inspect(tool, *args, reject=b"proof extractor requires MoveNext")
    else:
        if (data["layout"] != "state-machine" or body["name"] != "MoveNext"
                or body["token"] == source["token"] or not body["owner"].startswith(source["owner"] + "+")):
            raise ValueError(f"expected generated body for {name}")
        output = inspect(tool, *args)
        proof = json.loads(output)
        if any(body[key] != proof[key] for key in ("rows", "bytes", "roots")):
            raise ValueError(f"diagnostic and proof disagree on {name}")
        if baseline and inspect(baseline, *args) != output:
            raise ValueError(f"proof output changed for {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", nargs="?", type=Path, help="four disposable builds, otherwise check the current library")
    parser.add_argument("--inspector", type=Path, default=INSPECT)
    parser.add_argument("--baseline", type=Path, help="compare all conventional proof outputs byte for byte")
    args = parser.parse_args()
    inspect(args.inspector, "--async-body", reject=b"supported async method")
    inspect(args.inspector, "--async-body", "ReadFailed", "unused", reject=b"supported async method")
    if not args.work:
        check(args.inspector, args.baseline, ROOT / PUBLIC, "RequestLine", False)
        return
    with ThreadPoolExecutor(max_workers=2) as pool:
        for arm in ARMS:
            jobs = [pool.submit(check, args.inspector, args.baseline, args.work / arm / path,
                                name, arm in ("hybrid", "runtime"))
                    for path, names in ((PUBLIC, COMMON), (DIRECT, COMMON + FIXTURE)) for name in names]
            for job in jobs:
                job.result()
            print(arm, len(jobs), "method bodies checked", flush=True)


if __name__ == "__main__":
    main()
