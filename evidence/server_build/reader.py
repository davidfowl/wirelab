"""Replay request proofs or the public regression suite on a verified C# kit."""
import argparse
from collections import Counter
from contextlib import chdir, redirect_stdout
from hashlib import sha256
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

from verification import request_fields, request_sizes
from . import check, download

ROOT = check.ROOT
HEAD = ("checked", "handled", "noBareLineEnd", "reached")
SIZES = ("digits", "counters", "increment", "requestLine")
FIELDS = ("names", "presence", "conflict")
PUBLIC = ("csharp 130 requests for 11 records: 109 refused with one empty reply and a close, "
          "21 served with the successor, 4 Range fields ignored, then served a GET. 0 recorded differences")
FRAME = ("meaning", "agreement", "noRequestEof", "conflictingFields", "handoff")


def reports(lines, module, names):
    """Require each proof's own axiom report, even on a successful Lean exit."""
    entries = [line for line in lines if line.startswith(f"'{module}.")]
    if (any("sorryAx" in line for line in lines)
            or [line.split("'")[1] for line in entries] != [f"{module}.{name}" for name in names]):
        raise ValueError(f"incomplete {module} proof reports")
    return entries


def prove(dll, work):
    spec = importlib.util.spec_from_file_location("head_paths", ROOT / "evidence/check-head-paths.py")
    head = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(head)
    lean = work / "lean"
    # HeadPaths builds Policy and Selector in this fresh directory too.
    # Keep the extractor summary separate from the machine-readable receipt.
    with redirect_stdout(sys.stderr):
        paths = head.verify(dll, lean, head.tables(dll))
    subprocess.run([sys.executable, "-B", ROOT / "tools/cil.py", "--selector", dll],
                   cwd=work, check=True, timeout=60)
    subprocess.run([sys.executable, "-B", ROOT / "verification/grant_contract.py",
                    ROOT / "src/rattle/framing/src/lib.rt", "FrameSpec.lean", "--framing"],
                   cwd=lean, check=True, timeout=60)
    shutil.copyfile(ROOT / "lean/FramingBridge.lean", lean / "FramingBridge.lean")
    lines = []
    for name in ("Observed", "FrameSpec", "FramingBridge"):
        result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                                cwd=lean, env=dict(os.environ, LEAN_PATH=str(lean)),
                                check=True, capture_output=True, text=True, timeout=180)
        lines.extend(result.stdout.splitlines())
    axioms = (reports(paths, "HeadPaths", HEAD) + reports(lines, "Observed", ("selectorCorrect",))
              + reports(lines, "FramingBridge", FRAME))
    for module, name, expected in ((request_sizes, "RequestSizes", SIZES),
                                   (request_fields, "RequestFields", FIELDS)):
        folder = work / name
        folder.mkdir()
        axioms.extend(reports(module.verify(dll, folder), name, expected))
    return axioms


def run(archives, revision):
    digest = (archives / "dotnet.sha256").read_text().strip()
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    with download.verified_builds(archives / "dotnet.zip", "dotnet", revision, digest) as (root, record):
        dll = check.dotnet.tested_library(root, record)
        library = sha256(dll.read_bytes()).hexdigest()
        with TemporaryDirectory() as work:
            axioms = prove(dll, Path(work).resolve())
        if check.dotnet.tested_library(root, record) != dll or sha256(dll.read_bytes()).hexdigest() != library:
            raise ValueError("tested library changed during proof")
    return dict(revision=revision, harness=harness, archive=digest, library=library, axioms=axioms)


def _runtime():
    lines = subprocess.check_output(["dotnet", "--list-runtimes"], text=True).splitlines()
    version, = [line.split()[1] for line in lines if line.startswith("Microsoft.NETCore.App 11.0.")]
    return version


def public(archives, revision):
    """Replay the published C# checks in a fresh loopback namespace on both archived examples."""
    from tests.library import chunk_metadata, cve_public, deadlines

    if not __debug__ or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise ValueError("requires enabled assertions and isolated loopback")
    example = "examples/csharp/bin/Release/net11.0/Example.dll"
    if cve_public.EXAMPLES["csharp"] != (["dotnet", example], 18096):
        raise ValueError("unexpected C# example command or port")
    digest = (archives / "dotnet.sha256").read_text().strip()
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    counts = Counter(name for name, *_ in cve_public.CASES)
    if counts["CVE-2025-55315"] != 20 or counts["CVE-2026-88092"] != 3:
        raise ValueError("expected both published request reader case sets")
    inputs, roots = {}, {}
    with download.verified_builds(archives / "dotnet.zip", "dotnet", revision, digest) as (root, record):
        for name in ("tests/library/cve_public.py", "tests/library/consumers.py", "tests/interop.py",
                     "tests/library/deadlines.py", "tests/library/chunk_metadata.py", "tests/library/boundaries.py",
                     "tests/server/metadata_checks.py", "conformance/request_body.py", "conformance/run.py"):
            data = (ROOT / name).read_bytes()
            if data != subprocess.check_output(["git", "show", f"{revision}:{name}"], cwd=ROOT):
                raise ValueError("public check differs from the candidate")
            inputs[name] = sha256(data).hexdigest()
        command = ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll", "--request-body"]
        runtime = _runtime()
        # verified_builds extracts a shared kit. tested_library reads it relative to each build.
        (root / "longer-right/conformance").symlink_to(root / "conformance", target_is_directory=True)
        for label, build in (("left", root), ("longer-right", root / "longer-right")):
            check.dotnet.tested_library(build, record)
            output = StringIO()
            with chdir(build), redirect_stdout(output):
                try:
                    cve_public.check("csharp")
                    chunk_metadata.check("csharp", command)
                    deadlines.check("csharp")
                except Exception:
                    raise ValueError("public C# regression check failed") from None
            check.dotnet.tested_library(build, record)
            summary = output.getvalue().splitlines()
            if (len(summary) != 3 or summary[0] != PUBLIC
                    or summary[1] != "csharp passed buffered and streaming chunk metadata at limit - 1, limit and limit + 1"
                    or not summary[2].startswith("csharp idle after a reply ")
                    or not summary[2].endswith("s, fresh connection served")):
                raise ValueError("unexpected public C# summary")
            roots[label] = dict(cases=summary[0], metadata=summary[1], deadlines=summary[2])
    return dict(revision=revision, harness=harness, python=platform.python_version(), dotnet=runtime,
                archive=digest, inputs=inputs, library=record["files"]["Http11.dll"],
                example=record["files"]["Example.dll"], checks=record["files"]["Checks.dll"],
                cases=dict(sorted(counts.items())), roots=roots)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--public", action="store_true",
                        help="run the published regression suite in a fresh loopback-only namespace")
    args = parser.parse_args()
    action = public if args.public else run
    print(json.dumps(action(args.archives, args.revision), indent=2))
