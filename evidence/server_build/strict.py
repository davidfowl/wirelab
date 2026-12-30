"""Check one complete native verification against three Actions ZIP digests, offline."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from zipfile import BadZipFile, ZipFile

from scripts.ci import verify_part

ROOT = Path(__file__).resolve().parents[2]
COMPILER = re.compile(rb"([0-9a-f]{64})  \.\./\.tools/rattle/rattle/build/rattle")


def verify(directory, revision, workflow, run, attempt, digests):
    """Read only. Regenerate the strict scripts locally, never execute archived code."""
    if not all(re.fullmatch("[0-9a-f]{40}", sha) for sha in (revision, workflow)):
        raise ValueError("need full source and workflow commits")
    if run < 1 or attempt < 1 or len(digests) != 3:
        raise ValueError("need one run, one attempt and three ZIP digests")

    def source(path):
        return subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=ROOT)

    if source("scripts/ci/verify_part.py") != Path(verify_part.__file__).read_bytes():
        raise ValueError("use the splitter from the requested checkout")
    script = source("verify.sh").decode()
    records = []
    for index, digest in enumerate(digests, 1):
        name = f"verify-{index}-{attempt}.zip"
        data = (directory / name).read_bytes()
        actual = sha256(data).hexdigest()
        if actual != digest.removeprefix("sha256:"):
            raise ValueError(f"{name} differs from the GitHub digest")
        with ZipFile(BytesIO(data)) as archive:
            if sorted(archive.namelist()) != ["machine.txt", "part.txt", "verify.log"]:
                raise ValueError(f"{name} has incomplete or unexpected evidence")
            if not archive.getinfo("verify.log").file_size or archive.testzip() is not None:
                raise ValueError(f"{name} has a missing or corrupt trace")
            machine = archive.read("machine.txt").splitlines()
            part = archive.read("part.txt")
        if not machine or machine[0] != revision.encode():
            raise ValueError(f"{name} checked out another revision")
        compilers = [m[1].decode() for line in machine if (m := COMPILER.fullmatch(line))]
        if len(compilers) != 1 or (records and records[0]["rattle"] != compilers[0]):
            raise ValueError(f"{name} has a missing or different Rattle compiler")
        expected = sha256(verify_part.part(script, index, 3).encode()).hexdigest()
        header = (f"run={run}\nattempt={attempt}\nworkflow={workflow}\npart={index}/3\n"
                  f"keep_going=false\nscript_sha256={expected}\n")
        if part != (header + "exit=0\n").encode():
            raise ValueError(f"{name} does not record a successful strict part for this run and script")
        records.append(dict(archive=name, sha256=actual, script=expected, rattle=compilers[0]))
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--run", type=int, required=True)
    parser.add_argument("--attempt", type=int, required=True)
    parser.add_argument("--digests", nargs=3, required=True, metavar=("FIRST", "SECOND", "THIRD"))
    args = parser.parse_args()
    try:
        parts = verify(args.directory, args.revision, args.workflow, args.run, args.attempt, args.digests)
    except (OSError, ValueError, BadZipFile, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Could not verify the three archives. {error}\n")
    print(json.dumps(dict(revision=args.revision, workflow=args.workflow, run=args.run,
                          attempt=args.attempt, parts=parts), indent=2))
