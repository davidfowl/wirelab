"""Compile independent startup variants, then measure them one process at a time."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..run import build

PLANS = {"first": ("stock", "async", "split", "lift"),
         "wave": ("stock", "async", "wave")}


def order(arms):
    forward = [(arm, observer) for observer in ("shared", "dedicated") for arm in arms]
    return forward + forward[::-1]


def main():
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2":
        raise SystemExit("Set DOTNET_PROCESSOR_COUNT=2 for this comparison")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", choices=PLANS)
    arms = PLANS[cli.parse_args().plan]
    with TemporaryDirectory() as tmp:
        with ThreadPoolExecutor(max_workers=2) as pool:
            apps = dict(zip(arms, pool.map(lambda arm: build(Path(tmp) / arm, "Front", arm), arms)))
        for index, (arm, observer) in enumerate(order(arms)):
            print(index, arm, observer, file=sys.stderr, flush=True)
            result = subprocess.run(["dotnet", apps[arm], arm, observer], text=True, check=True,
                                    stdout=subprocess.PIPE, timeout=180)
            for line in result.stdout.splitlines():
                print(json.dumps(dict(run=index, arm=arm, **json.loads(line)),
                                 separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
