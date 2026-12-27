"""Repeat just churn after 1,000 complete requests on each new store."""
import argparse
import gzip
import os
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch

from bench.scale.requests import run as requests
from tests.server.admission.probe import instrument
from . import timing

COUNT = 4000
WARM = 1000


def run(work):
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("use assertions and four CPUs")
    client = work / "warm"
    client.mkdir()
    for name in ("main.go", "wire.go"):
        shutil.copy(requests.HERE / name, client)
    # Same exchange and EOF checks in both windows. Leave all original limits
    # in place on the repository driver and keep its short trials for replay.
    instrument(client / "main.go", [
        ("count > 80", f'(count > 80 && (mode != "churn" || count != {COUNT}))'),
        ("if _, err = perform(port, c, req, ops[0]);",
         f"for range {WARM} {{\n\tif _, err = perform(port, c, req, ops[0]);"),
        ("samples := make([]sample, count)", "}\n\tsamples := make([]sample, count)"),
    ])
    subprocess.run(["go", "build", "-o", "churn", "main.go", "wire.go"], cwd=client, check=True)
    binary = timing.digest(client / "churn")
    with (gzip.open(work / "warm.jsonl.gz", "xt") as out,
          patch.object(timing, "COHORTS", 1),
          patch.dict(requests.CASES, {"churn": ("churn", 0, COUNT)})):
        for n, case, name in timing.launches():
            if case != "churn":
                continue
            root = work / ("stock" if name == "repeat" else name)
            ids = timing.identity(root)
            info = dict(round=n, server=name, churn=binary, warmup=WARM, **ids)
            print(n, name, flush=True)
            timing.measure(client, root, case, out, info)
            if timing.identity(root) != ids or timing.digest(client / "churn") != binary:
                raise ValueError("build changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    run(parser.parse_args().work.resolve())
