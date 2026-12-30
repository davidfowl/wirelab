"""Run the shared upload check on the first retained build, or replay its record."""
import argparse
from contextlib import chdir
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from . import check
from tests.server.admission.qualification import aggregate

SERVERS = {"dotnet": "csharp", "blood": "blood", "rattle": "rattle"}


def validate(record, result):
    """Bind the existing nine-stage verdict to the pair that passed conformance."""
    language = record["language"]
    server = SERVERS[language]
    if not re.fullmatch("[0-9a-f]{40}", result.get("harness", "")):
        raise ValueError("missing harness revision")
    if (record["roots"] != 2 or result.get("revision") != record["revision"] or
            result.get("language") != language or result.get("server") != server):
        raise ValueError("wrong build or server")
    names = ("Checks.dll", "Http11.dll") if language == "dotnet" else (check.BINARIES[language][1],)
    if result.get("hashes") != [record["files"][name] for name in names]:
        raise ValueError("wrong adapter hashes")
    if (result.get("fd_limit") != aggregate.LIMIT or
            result.get("rss_limit_mib") != aggregate.RSS_MIB[server]):
        raise ValueError("changed resource limits")
    if result.get("passed") is not True:
        raise ValueError("measurement failed")
    rows = result["samples"]
    if any("observed_peak_kib" not in row or "settling_kib" not in row for row in rows):
        raise ValueError("missing peak or settling samples")
    aggregate.validate(server, rows)


def measure(root, record, output):
    language, revision = record["language"], record["revision"]
    server = SERVERS[language]

    def verify_programs():
        if check.outputs(root, language, revision) != record["files"]:
            raise ValueError("retained files differ from the build record")

    # The standalone adapter commands are relative to a build root. Import
    # the driver from the checkout first, then run in the retained tree.
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=check.ROOT, text=True).strip()
    with TemporaryDirectory() as tmp, output.open("x") as stream:
        path = Path(tmp).resolve() / "measurement.json"
        result = dict(harness=harness, revision=revision, language=language, server=server, passed=False)
        try:
            verify_programs()
            try:
                with chdir(root):
                    aggregate.run(server, path)
            finally:
                # Failed schedules still record where credit was lost.
                if path.exists() and path.stat().st_size:
                    result.update(json.loads(path.read_text()))
            verify_programs()
            validate(record, result)
        except Exception as error:
            result.update(passed=False, failure=type(error).__name__)
            raise
        finally:
            print(json.dumps(result), file=stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=SERVERS, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--root", type=Path, required=True, help="retained tree or directory of saved records")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path, help="run once and write a new limits record")
    action.add_argument("--replay", type=Path, help="check a saved limits record without running a server")
    args = parser.parse_args()
    record = json.loads((args.root / (args.language + ".json")).read_text())
    if (not re.fullmatch("[0-9a-f]{40}", args.revision) or record["revision"] != args.revision or
            record["language"] != args.language or record["roots"] != 2):
        parser.error("expected a paired build of the requested revision and language")
    if args.output:
        measure(args.root, record, args.output)
    else:
        validate(record, json.loads(args.replay.read_text()))
        print(args.language, "verified shared upload limits for", args.revision)
