"""Run the frozen RFC and duplex tests against each retained server copy."""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from evidence.server_build import check, download, limits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=check.NAMES, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    language = args.language
    with (args.records / "archives.csv").open() as source:
        digest, = [r["sha256"] for r in csv.DictReader(source)
                   if r["name"] == f"candidate-{language}.zip"]
    report = dict(revision=args.revision, language=language, archive=digest, runs=[], passed=False)
    with download.verified_builds(args.archive, language, args.revision, digest) as (root, kit):
        if kit != json.loads((args.records / f"{language}.json").read_bytes()):
            raise ValueError("different candidate kit")
        with TemporaryDirectory() as temp, args.output.open("x") as stream:
            # Keep the drivers at the same revision even after other work lands.
            files = subprocess.check_output(["git", "archive", args.revision, "--",
                                             "tests/*.py", "conformance/*.py"], cwd=check.ROOT)
            subprocess.run(["tar", "-xf", "-"], cwd=temp, input=files, check=True)
            env = dict(os.environ, PYTHONPATH=temp)
            for key in ("BLOOD_EXAMPLE", "BLOOD_CHECKS", "RATTLE_EXAMPLE", "PYTHONOPTIMIZE"):
                env.pop(key, None)
            try:
                for name, build in (("left", root), ("longer-right", root / "longer-right")):
                    for test in ("rfc9112", "duplex"):
                        row = dict(root=name, test=test)
                        report["runs"].append(row)
                        cmd = [sys.executable, "-B", "-m", "tests.library." + test, limits.SERVERS[language]]
                        result = subprocess.run(cmd, cwd=build, env=env, timeout=180,
                                                stdout=subprocess.PIPE, text=True)
                        row.update(exit=result.returncode, checks=result.stdout.splitlines())
                        result.check_returncode()
                        if not row["checks"]:
                            raise ValueError("empty check output")
                    if check.outputs(build, language, args.revision) != kit["files"]:
                        raise ValueError("program changed during tests")
                report["passed"] = True
            finally:
                print(json.dumps(report, indent=2), file=stream)


if __name__ == "__main__":
    main()
