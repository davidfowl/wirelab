"""Run the workflow's Lean checks against the library in a verified candidate ZIP."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from . import check, download


def prove(root, record):
    path = root / "dotnet.json"
    path.write_text(json.dumps(record))
    subprocess.run([sys.executable, "-B", "evidence/check-error-writer.py",
                    "--tested-kit", root, "--record", path], cwd=check.ROOT, check=True)


def run(archives, revision):
    digest = (archives / "dotnet.sha256").read_text().strip()
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=check.ROOT, text=True).strip()
    with download.verified_builds(archives / "dotnet.zip", "dotnet", revision, digest) as (root, record):
        # Both builds and all application copies agree. The reader uses the
        # Checks copy and matches the kit and its report before and after Lean.
        prove(root, record)
        return dict(revision=revision, harness=harness, archive=digest, library=record["files"]["Http11.dll"],
                    passed=["EOFIL", "HeadEOF", "WriterIL"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--archives", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.archives, args.revision), indent=2))
