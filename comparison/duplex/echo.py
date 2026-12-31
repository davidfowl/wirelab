"""Check archived example servers behind nginx, using the same echo clients as direct pairs."""
import argparse
from contextlib import chdir, nullcontext
import csv
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from evidence.server_build import check, download, pairs
from tests.interop import server
from tests.library import clients
from . import buffered, proxy

POST = "POST /echo 200 200"
GET = "GET / 200 200"
REQUESTS = {
    "stream": [POST] * 4 + [GET],
    "buffered": [GET, "HEAD / 200 200", POST, GET, "GET /missing 404 404"],
    "continue": [POST, GET],
}
STREAM = "Four streamed uploads and downloads of 262171 bytes plus successor passed"


def matrix():
    for origin in pairs.LIBRARIES:
        for client in pairs.LIBRARIES:
            yield dict(server=origin, client=client, profile="stream", route="nginx")
        for profile in ("buffered", "continue"):
            for route in ("direct", "nginx"):
                yield dict(server=origin, client="observer", profile=profile, route=route)


def inputs(records, revision):
    """Require the direct baseline and the same proxy used for the trailer comparison."""
    kits = {name: json.loads((records / f"{name}.json").read_bytes()) for name in check.NAMES}
    direct = json.loads((records / "pairs.json").read_bytes())
    pairs.validate(direct, revision, kits)
    with (records / "archives.csv").open() as stream:
        hashes = {row["name"]: row["sha256"] for row in csv.DictReader(stream)}
    archives = {name: hashes[f"candidate-{name}.zip"] for name in kits}
    baseline = json.loads((records / "interop/nginx.json").read_bytes())
    if (direct["archives"] != archives or baseline["revision"] != revision
            or baseline["archives"] != archives):
        raise ValueError("direct or proxy baseline used different inputs")
    return dict(revision=revision, archives=archives, nginx=baseline["nginx"]), kits


def check_case(row, case):
    profile = case["profile"]
    steps = [STREAM] if profile == "stream" else buffered.EXPECTED[profile]
    expected = dict(case, steps=steps, status="passed")
    if case["route"] == "nginx":
        origin = clients.EXAMPLES[case["server"]][1]
        log = row.get("log", "")
        lines = proxy.observations(log, origin)
        connection = lines[0].split()[0] if lines else ""
        sequence = [f"{connection} {i} {request}" for i, request in enumerate(REQUESTS[profile], 1)]
        if not connection.isdecimal() or lines != sequence:
            raise ValueError("wrong downstream connection, order, upstream or final status")
        expected.update(log=log)
    if row != expected:
        raise ValueError(f"incomplete or different exchange for {case}")


def validate(report, expected):
    if (report.get("filesCheckedAfter") is not True or any(report.get(k) != v for k, v in expected.items())
            or not re.fullmatch("[0-9a-f]{40}", report.get("harness", ""))):
        raise ValueError("incomplete record or different build")
    for row, case in zip(report["results"], matrix(), strict=True):
        check_case(row, case)


def exchange(row, case, nginx):
    program, origin = clients.EXAMPLES[case["server"]]
    edge = proxy.logged_edge(nginx, origin, row) if case["route"] == "nginx" else nullcontext(origin)
    row.update(status="running", steps=[])
    try:
        with server([*program, str(origin)], origin), edge as port:
            if case["profile"] == "stream":
                row["steps"].append(clients.stream_echo(case["client"], case["server"], port))
            else:
                buffered.exchange(port, case["profile"], row["steps"])
        row["status"] = "passed"
        check_case(row, case)
    except (AssertionError, OSError, ValueError, RuntimeError, EOFError, HTTPException,
            subprocess.SubprocessError) as error:
        row.update(status="failed", failure=type(error).__name__)


def stage(root, archives, expected, kits):
    for name in ("rattle", "blood", "dotnet"):
        with download.verified_builds(archives / f"{name}.zip", name, expected["revision"],
                                      expected["archives"][name]) as (build, record):
            if record != kits[name]:
                raise ValueError(f"different {name} release files")
            # Move just the checked first-root outputs before the temporary
            # extraction is cleaned up. Keep the native verdict files separate.
            for path in check.output_paths(build, name):
                (root / path).parent.mkdir(exist_ok=True, parents=True)
                (build / path).rename(root / path)


def run(archives, nginx, output, expected, kits):
    if not __debug__ or any(os.environ.get(k) for k in ("BLOOD_EXAMPLE", "RATTLE_EXAMPLE", "BLOOD_CHECKS")):
        raise ValueError("enable assertions and unset program overrides")
    if proxy.identity(nginx) != expected["nginx"]:
        raise ValueError("different nginx binary or configuration")
    report = dict(expected, harness=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                  results=[dict(case, status="skipped") for case in matrix()], filesCheckedAfter=False)
    with TemporaryDirectory() as temp, output.open("x") as stream:
        root = Path(temp).resolve()

        def save():
            stream.seek(0)
            json.dump(report, stream, indent=2)
            stream.write("\n")
            stream.truncate()
            stream.flush()

        save()
        stage(root, archives, expected, kits)
        with chdir(root):
            for row, case in zip(report["results"], matrix(), strict=True):
                try:
                    exchange(row, case, nginx)
                finally:
                    save()
                print(*case.values(), row["status"], flush=True)
        if (proxy.identity(nginx) != expected["nginx"] or
                any(check.outputs(root, name, expected["revision"]) != kit["files"] for name, kit in kits.items())):
            raise ValueError("programs or proxy changed")
        report["filesCheckedAfter"] = True
        save()
    validate(report, expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--nginx", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="new capture, or existing record for offline replay")
    args = parser.parse_args()
    if bool(args.nginx) != bool(args.archives):
        parser.error("capture needs both --archives and --nginx")
    expected, kits = inputs(args.records, args.revision)
    if args.archives:
        run(args.archives, args.nginx.resolve(), args.output, expected, kits)
    else:
        validate(json.loads(args.output.read_bytes()), expected)
    print("Verified all echo, buffered and Continue exchanges")
