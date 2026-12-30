"""Run the direct library pairings on verified release artifacts, without a rebuild."""
import argparse
from contextlib import chdir
from itertools import product
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from . import check, download
from tests.interop import server as listen
from tests.library import clients, duplex, upload_trailers

LIBRARIES = ("csharp", "blood", "rattle")


def matrix(status):
    return [dict(profile=profile, client=client, server=server, status=status)
            for profile, server, client in product(("echo", "trailers"), LIBRARIES, LIBRARIES)]


def exchange(profile, client, server):
    if profile == "echo":
        command, port = clients.EXAMPLES[server]
        with listen([*command, str(port)], port):
            clients.stream_echo(client, server, port)
    elif profile == "trailers":
        with duplex.host(server, "normal") as port:
            upload_trailers.deliver(client, clients.STREAMING[client], server, port)
    else:
        raise ValueError("unknown pairing profile")


def validate(report, revision, records):
    """Compare the saved verdict with independent build records, without opening sockets."""
    if not re.fullmatch("[0-9a-f]{40}", revision) or report.get("revision") != revision:
        raise ValueError("wrong candidate")
    if not re.fullmatch("[0-9a-f]{40}", report.get("harness", "")):
        raise ValueError("missing harness revision")
    for language in check.NAMES:
        record = records[language]
        if (record["revision"], record["language"], record["roots"]) != (revision, language, 2):
            raise ValueError("wrong build record")
        if not re.fullmatch("[0-9a-f]{64}", report.get("archives", {}).get(language, "")):
            raise ValueError("missing archive digest")
        if report.get("files", {}).get(language) != record["files"]:
            raise ValueError("different program hashes")
    if report.get("passed") is not True or report.get("results") != matrix("passed"):
        raise ValueError("incomplete or failed pairing matrix")


def run(archives, revision, output):
    if not __debug__:
        raise ValueError("the wire checks require Python assertions")
    if any(key in os.environ for key in ("BLOOD_EXAMPLE", "RATTLE_EXAMPLE", "BLOOD_CHECKS")):
        raise ValueError("unset the adapter overrides before testing retained files")
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=check.ROOT, text=True).strip()
    report = dict(revision=revision, harness=harness, archives={}, files={},
                  results=matrix("skipped"), passed=False)
    records = {}

    def check_programs(root):
        for language, record in records.items():
            if check.outputs(root, language, revision) != record["files"]:
                raise ValueError(f"{language} files differ from the archive")

    with TemporaryDirectory() as temp, output.open("x") as stream:
        root = Path(temp).resolve()

        def save():
            # Leave a readable prefix even when a later process times out.
            stream.seek(0)
            json.dump(report, stream, indent=2)
            stream.write("\n")
            stream.truncate()
            stream.flush()

        try:
            for language in check.NAMES:
                digest = (archives / f"{language}.sha256").read_text().strip()
                record = download.verify(archives / f"{language}.zip", language, revision, digest, stage=root)
                records[language] = record
                report["archives"][language] = digest
                report["files"][language] = record["files"]
            check_programs(root)
            save()
            with chdir(root):
                for row in report["results"]:
                    print(row["profile"], row["client"], "to", row["server"], flush=True)
                    row["status"] = "running"
                    save()
                    try:
                        exchange(row["profile"], row["client"], row["server"])
                    except Exception:
                        row["status"] = "failed"
                        raise
                    row["status"] = "passed"
            check_programs(root)
            report["passed"] = True
            validate(report, revision, records)
        except Exception as error:
            report.update(passed=False, failure=type(error).__name__)
            raise
        finally:
            save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--archives", type=Path, help="directory of verified workflow ZIPs and digest files")
    source.add_argument("--records", type=Path, help="directory of build records for offline checking")
    parser.add_argument("--output", type=Path, required=True, help="new result, or existing result with --records")
    args = parser.parse_args()
    if args.archives:
        run(args.archives, args.revision, args.output)
    else:
        records = {name: json.loads((args.records / f"{name}.json").read_text()) for name in check.NAMES}
        validate(json.loads(args.output.read_text()), args.revision, records)
        print("Verified both profiles on nine pairs for", args.revision)
