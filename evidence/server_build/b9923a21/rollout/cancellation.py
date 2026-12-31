"""Run the archived C# ownership and listener checks under tools/netns.py."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess

from evidence.server_build import check, download, reader
from spec.vigil import check as vigil

RC = Path(__file__).resolve().parents[1]
REVISION = "b9923a213f3c5b19a75e137ca252a088fd195573"
TRACES = {"generation-credit": "generation_credit", "listener-stop": "listener_outcomes"}
SUMMARIES = {
    "body-budget": b"18 shared body budget checks passed.\n",
    "early-hints": (b"One response budget for HTTP/1.1 and HTTP/1.0 at offsets -1, 0, 1.\n"
                    b"Early Hints passed count, invalid metadata, partial write, flush, deadline and ownership checks.\n"),
}


def observe(build, record):
    dll = check.dotnet.tested_library(build, record).with_name("Checks.dll")
    outputs = {}
    for mode in (*TRACES, *SUMMARIES):
        result = subprocess.run(["dotnet", dll, mode], cwd=build, capture_output=True, check=True, timeout=200)
        if result.stderr:
            raise ValueError(f"unexpected diagnostics from {mode}")
        if mode in TRACES:
            model = TRACES[mode]
            trace = vigil.HERE / "traces" / (model + ".trace")
            # The historical build identifiers in the comment header belong to another run.
            header, expected = trace.read_bytes().split(b"\n\n", 1)
            if not all(line.startswith(b"-- ") for line in header.splitlines()) or result.stdout != expected:
                raise ValueError(f"changed {mode} recording")
            ok, text = vigil.judge_text(vigil.HERE / (model + ".vigil"), result.stdout.decode(), "ms")
            if not ok or "every property holds" not in text:
                raise ValueError(f"Vigil rejected {mode}")
            outputs[mode] = dict(trace=trace.name, marks=len(expected.splitlines()) - 3,
                                 sha256=sha256(result.stdout).hexdigest())
        else:
            if result.stdout != SUMMARIES[mode]:
                raise ValueError(f"changed {mode} summary")
            outputs[mode] = result.stdout.decode().splitlines()
    check.dotnet.tested_library(build, record)
    return outputs


def run(archive):
    if not __debug__ or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise ValueError("requires enabled assertions and isolated loopback")
    with (RC / "archives.csv").open() as entries:
        kit, = (row for row in csv.DictReader(entries) if row["name"] == "candidate-dotnet.zip")
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=check.ROOT, text=True).strip()
    runtime = reader._runtime()
    roots = {}
    with download.verified_builds(archive, "dotnet", REVISION, kit["sha256"]) as (root, record):
        if record != json.loads((RC / "dotnet.json").read_bytes()):
            raise ValueError("archive differs from published RC10 build record")
        (root / "longer-right/conformance").symlink_to(root / "conformance", target_is_directory=True)
        for name, build in (("left", root), ("longer-right", root / "longer-right")):
            roots[name] = observe(build, record)
    # Both outputs match the trace bodies above. Reuse the original six trace mutations.
    vigil.generation_credit()
    vigil.listener_outcomes()
    return dict(revision=REVISION, harness=harness, observer=sha256(Path(__file__).read_bytes()).hexdigest(),
                archive=kit["sha256"], dotnet=runtime, checks=record["files"]["Checks.dll"],
                library=record["files"]["Http11.dll"], vigil=sha256(vigil.VIGIL.read_bytes()).hexdigest(),
                controls=["expiry", "refusal", "refund", "separate", "outer", "disposed"], roots=roots)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="RC10 candidate-dotnet.zip")
    print(json.dumps(run(parser.parse_args().archive), indent=2))
