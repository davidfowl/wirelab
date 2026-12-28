"""Run the shared Vigil schedules against the current C17 build mode."""
from pathlib import Path
import subprocess
import sys

from tests.framing.marks import run as framing
from tests.framing.reuse import run as reuse
from tests.framing.vectors import run as vectors
from tests.server.shutdown.vigil import run as shutdown

VIGIL = Path(__file__).resolve().parents[3] / "vigil"


def judge(name, trace):
    cmd = [VIGIL / "bin/vigil", "judge", VIGIL / f"models/{name}.vigil", trace, "--unit", "ns"]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)
    if result.returncode:
        print(result.stdout, file=sys.stderr)
        result.check_returncode()
    print(f"C17 {name} trace and controls matched Vigil", flush=True)


def check(work):
    # The runners ordinarily point at release hosts. Use the three binaries
    # linked against this mode's private archive instead.
    framing.SERVERS["c17"] = vectors.SERVERS["c17"] = [str(work / "marks")]
    reuse.SERVERS["c17"] = [str(work / "reuse")]
    shutdown.BUILD["c17"] = lambda directory: [str(work / "stop"), "GRACE"]
    for name, runner in (("framing", framing), ("reuse", reuse)):
        trace = work / f"{name}.trace"
        runner.main(trace, ["c17"])
        judge(name, trace)
    if vectors.main(VIGIL.parent / "spec/vigil/vectors/body_len.jsonl", ["c17"]):
        raise SystemExit("C17 body length vectors failed")
    trace = work / "shutdown.trace"
    shutdown.record(trace, "c17", 1)
    judge("shutdown", trace)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
