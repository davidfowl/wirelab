"""Run exchange and listener accounting on the first build of each verified kit."""
import argparse
from contextlib import chdir
import csv
import json
from pathlib import Path
import re
import subprocess

from tests.library import outcomes
from . import check, download


def exercise(language, name):
    if language == "dotnet":
        host = ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll"]
        text = subprocess.check_output([*host, "metrics"], text=True, timeout=90)
        result = re.fullmatch(r"([1-9][0-9]*) outcome schedules passed\.\n", text)
        if not result:
            raise ValueError("missing .NET exchange schedule count")
        count = int(result[1])
        command = [*host, "--outcomes"]
    else:
        command = outcomes.ADAPTERS[name]
        count = outcomes.check(command, rattle=language == "rattle")
    print(f"-- {name} passed {count} exchange schedules", flush=True)
    outcomes.listener_trace(command, name)


def run(archives, records, revision):
    if not __debug__:
        raise ValueError("outcome checks require Python assertions")
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=check.ROOT, text=True).strip()
    with (records / "archives.csv").open() as stream:
        inventory = list(csv.DictReader(stream))
    print(f"-- Candidate {revision}\n-- Observer {harness}", flush=True)
    for language, name in check.NAMES.items():
        archive = archives / f"{language}.zip"
        digest, = [r["sha256"] for r in inventory if r["name"] == f"candidate-{language}.zip"]
        with download.verified_builds(archive, language, revision, digest) as (root, record):
            if record != json.loads((records / f"{language}.json").read_bytes()):
                raise ValueError(f"different {language} build record")
            print(f"-- {language}.zip SHA-256 {digest}", flush=True)
            with chdir(root):
                exercise(language, name)
            if check.outputs(root, language, revision) != record["files"]:
                raise ValueError(f"changed {language} files")
    print("-- All three kits checked after execution")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    run(args.archives, args.records, args.revision)
