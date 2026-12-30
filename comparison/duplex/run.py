"""Check the archived /first hosts with standard HTTP/1.1 clients on private loopback."""
import argparse
from contextlib import chdir, nullcontext
from itertools import product
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from . import proxy
from evidence.server_build import check, download
from tests.library import duplex

HERE = Path(__file__).resolve().parent
STEPS = ["continue", "ack", "complete", "reused"]
SERVERS = {"dotnet": "csharp", "blood": "blood", "rattle": "rattle"}
CLIENTS = ("go", "node")
FRAMING = ("fixed", "chunked")
TIMEOUT = 15


def matrix():
    return [dict(server=server, client=client, framing=framing, status="skipped")
            for server, client, framing in product(SERVERS.values(), CLIENTS, FRAMING)]


def validate(rows, proxied=False):
    expected = matrix()
    if len(rows) != len(expected):
        raise ValueError("incomplete matrix")
    for row, case in zip(rows, expected):
        if proxied:
            proxy.validate(row.get("proxy", []))
            case["proxy"] = row["proxy"]
        if row != dict(case, status="passed", steps=STEPS, exit=0):
            raise ValueError(f"missing or failed exchange: {case}")


def exchange(row, command, nginx=None):
    row["status"] = "running"
    try:
        with duplex.host(row["server"], "normal") as origin, \
                (proxy.edge(nginx, origin, row) if nginx else nullcontext(origin)) as port:
            result = subprocess.run([*command, str(port), row["framing"]], stdout=subprocess.PIPE,
                                    timeout=TIMEOUT)
            row.update(steps=result.stdout.decode("ascii").splitlines(), exit=result.returncode)
        row["status"] = "passed" if result.returncode == 0 and row["steps"] == STEPS else "failed"
    except subprocess.TimeoutExpired as error:
        row.update(status="timeout", steps=(error.stdout or b"").decode("ascii").splitlines())
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        row.update(status="failed", failure=type(error).__name__)
        print(error, flush=True)


def version(*command):
    return subprocess.check_output(command, cwd=check.ROOT, text=True).strip()


def run(archives, revision, output, nginx=None):
    if not __debug__ or os.environ.get("BLOOD_CHECKS"):
        raise ValueError("enable assertions and unset BLOOD_CHECKS")
    report = dict(revision=revision, harness=version("git", "rev-parse", "HEAD"),
                  go=version("go", "version"), node=version("node", "--version"),
                  runtime=next(line.split(" [")[0] for line in version("dotnet", "--list-runtimes").splitlines()
                               if line.startswith("Microsoft.NETCore.App 11.")),
                  archives={}, results=matrix())
    if nginx:
        report["nginx"] = proxy.identity(nginx)
    with TemporaryDirectory() as tmp, output.open("x") as stream:
        root = Path(tmp).resolve()
        clients = {"go": [root / "client"], "node": ["node", HERE / "node.mjs"]}

        def save():
            stream.seek(0)
            json.dump(report, stream, indent=2)
            stream.write("\n")
            stream.truncate()
            stream.flush()

        save()
        records = {}
        for language in SERVERS:
            digest = (archives / f"{language}.sha256").read_text().strip()
            records[language] = download.verify(archives / f"{language}.zip", language, revision,
                                                digest, stage=root)
            report["archives"][language] = digest
        subprocess.run(["go", "build", "-o", root / "client", HERE / "main.go"], check=True)
        with chdir(root):
            for row in report["results"]:
                exchange(row, clients[row["client"]], nginx)
                print(row, flush=True)
                save()
        for language, record in records.items():
            if check.outputs(root, language, revision) != record["files"]:
                raise ValueError(f"{language} changed during the comparison")
        if nginx and proxy.identity(nginx) != report["nginx"]:
            raise ValueError("proxy or configuration changed during the comparison")
        report["filesCheckedAfter"] = True
        save()
        validate(report["results"], proxied=nginx is not None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--nginx", type=Path, help="local binary for a fresh loopback proxy per case")
    args = parser.parse_args()
    run(args.archives, args.revision, args.output, args.nginx and args.nginx.resolve())
