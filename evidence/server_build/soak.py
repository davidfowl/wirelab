"""Build and retain the two load apps beside an already checked candidate kit."""
import argparse
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import build, check

PROJECT = Path("bench/soak/csharp")
PROBE = PROJECT / check.dotnet.OUTPUT
PROGRAM = {"dotnet": PROBE / "Probe.dll", "blood": Path("bench/soak/blood/soak"),
           "rattle": Path("src/rattle/bazel-bin/soak")}


def paths(language):
    if language == "dotnet":
        return [PROBE / name for name in ("Http11.dll", "Http11.pdb", "Probe.dll", "Probe.pdb",
                                          "Probe.deps.json", "Probe.runtimeconfig.json")]
    program = PROGRAM[language]
    return [program, program.with_suffix(".verdict")] if language == "rattle" else [program]


def files(root, record, *, downloaded=False):
    language = record["language"]
    program = PROGRAM[language]
    inventory = paths(language)
    if language == "dotnet":
        if {p.name for p in (root / PROBE).iterdir()} != {p.name for p in inventory}:
            raise ValueError("unexpected Probe outputs")
    elif not downloaded and not os.access(root / program, os.X_OK):
        raise ValueError("missing native executable")
    if language == "rattle" and (root / program).samefile(root / inventory[1]):
        raise ValueError("missing independent verdict file")

    digests = {}
    for path in inventory:
        data = (root / path).read_bytes()
        if not data or (path.suffix == ".dll" and record["revision"].encode() not in data):
            raise ValueError(f"empty output or missing revision in {path}")
        digest = sha256(data).hexdigest()
        if path.name in ("Http11.dll", "Http11.pdb") and digest != record["files"][path.name]:
            raise ValueError("Probe uses a different library")
        digests[str(path)] = digest
    if language == "rattle" and len(set(digests.values())) != 1:
        raise ValueError("Rattle verdict differs")
    return digests


def stage(roots, record, destination):
    left, right = roots
    expected = files(left, record)
    if files(right, record) != expected:
        raise ValueError("load builds differ")
    if any((left / path).samefile(right / path) for path in expected):
        raise ValueError("load builds share an output")
    destination.mkdir()
    for root, target in zip(roots, (destination, destination / "longer-right")):
        for path in expected:
            (target / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(root / path, target / path)
        if files(target, record) != expected:
            raise ValueError("staged load app differs")
    return expected


def compile_app(root, language, revision):
    if language == "dotnet":
        # Only the Probe project is absent from the conformance snapshot.
        # Restore offline, leaving the already built project reference alone.
        source = subprocess.check_output(["git", "archive", revision, "--", str(PROJECT)], cwd=check.ROOT)
        subprocess.run(["tar", "-xf", "-"], input=source, cwd=root, check=True)
        feed = root.parent / "packages/.build/packages"
        subprocess.run(["dotnet", "build", str(PROJECT), "-c", "Release", "-v:q",
                        "--no-dependencies", "--disable-build-servers", "-p:UseAppHost=false",
                        f"-p:SourceRevisionId={revision}", f"-p:RestoreSources={feed.resolve(strict=True)}",
                        f"-p:PathMap={root}=/_/wirelab"], cwd=root, check=True,
                       env=check.dotnet.environment(root / PROJECT))
        return check.inputs(source)
    if language == "blood":
        build.blood(root, [PROGRAM[language]])
    else:
        build.rattle(root, [":soak"])
    return {}


def route_args(language):
    """Arguments after the port for the small origin profile (#483)."""
    from bench.soak import origin, run

    # Only C# takes the slot limit in the second position. Omitting the
    # fourth argument on either native app leaves the nightly default of 512.
    if language == "dotnet":
        return [str(origin.CONNECTIONS), str(run.BUDGET)]
    return [str(origin.WORKERS), str(run.BUDGET), str(origin.CONNECTIONS)]


def exercise(root, language, arguments):
    """Run the existing route contract against the staged program, never a local fallback."""
    from bench.soak.origin import outcomes
    from bench.soak.rattle.routes import routes

    command = ["dotnet"] if language == "dotnet" else []
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    command.extend([str(root / PROGRAM[language]), str(port), *arguments])
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            asyncio.run(asyncio.wait_for(routes(port, child), timeout=15))
            output, _ = child.communicate(timeout=10)
            reporting = arguments[-1] == "--outcomes"
            if child.returncode or (not reporting and output != b"stopped\n"):
                raise ValueError("load app did not drain cleanly")
            if reporting:
                totals = outcomes.parse("C#" if language == "dotnet" else language, output)
                # Four credit/echo/settle requests on the primary socket,
                # one credit query on the second, six downloads and three uploads.
                if totals["Completed"] != 14 or sum(totals.values()) != 14:
                    raise ValueError("expected 14 completed route exchanges")
        finally:
            if child.poll() is None:
                child.kill()


def prepare(work, record, destination):
    language, revision = record["language"], record["revision"]
    roots = [work / "left", work / "longer-right"]
    expected = check.inputs(check.archive(language, revision))
    for root in roots:
        if check.inspect(root, language, revision, expected) != record["files"]:
            raise ValueError("candidate differs before building load app")
        additional = compile_app(root, language, revision)
        if check.inspect(root, language, revision, expected | additional) != record["files"]:
            raise ValueError("candidate differs after building load app")
    return stage(roots, record, destination)


def read_record(record_path, language, revision):
    data = record_path.read_bytes()
    record = json.loads(data)
    if (not re.fullmatch("[a-f0-9]{40}", revision) or type(record["roots"]) is not int or
            (record["language"], record["revision"], record["roots"]) != (language, revision, 2)):
        raise ValueError("expected the requested paired kit")
    return record, sha256(data).hexdigest()


def qualify(work, record_path, language, revision, destination):
    record, digest = read_record(record_path, language, revision)
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=check.ROOT, text=True).strip()
    result = dict(language=language, revision=revision, harness=harness,
                  kit_sha256=digest, route_args=route_args(language), passed=[])
    destination.mkdir()
    try:
        apps = destination / "apps"
        expected = prepare(work, record, apps)
        result["files"] = expected
        copies = (("left", apps), ("longer-right", apps / "longer-right"))
        for name, root in copies:
            exercise(root, language, result["route_args"])
            if files(root, record) != expected:
                raise ValueError("load app changed during checks")
            result["passed"].append(name)
        # #10. Record support only after both roots passed in this mode.
        arguments = [*result["route_args"], "--outcomes"]
        for _, root in copies:
            exercise(root, language, arguments)
            if files(root, record) != expected:
                raise ValueError("load app changed during outcome checks")
        result["outcome_args"] = arguments
    except Exception as error:
        result["failure"] = type(error).__name__
        raise
    finally:
        (destination / "soak.json").write_text(json.dumps(result, indent=2) + "\n")


def verify(path, digest, record_path, language, revision, harness):
    """Read an authenticated download without restoring modes or running its programs."""
    if not re.fullmatch("[a-f0-9]{40}", harness):
        raise ValueError("expected the full workflow commit")
    record, kit_digest = read_record(record_path, language, revision)
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("download differs from the GitHub artifact digest")
    with ZipFile(BytesIO(data)) as archive, TemporaryDirectory() as tmp:
        roots = ("apps", "apps/longer-right")
        expected = [f"{root}/{name}" for root in roots for name in paths(language)]
        if sorted(e.filename for e in archive.infolist() if not e.is_dir()) != sorted(expected + ["soak.json"]):
            raise ValueError("unexpected load archive inventory")
        result = json.loads(archive.read("soak.json"))
        for name in expected:
            target = Path(tmp) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
        for root in roots:
            hashes = files(Path(tmp) / root, record, downloaded=True)
            wanted = dict(language=language, revision=revision, harness=harness, kit_sha256=kit_digest,
                          route_args=route_args(language), passed=["left", "longer-right"], files=hashes)
            # RC6 can still be inspected and used without outcome collection.
            if "outcome_args" in result:
                wanted["outcome_args"] = [*wanted["route_args"], "--outcomes"]
            if result != wanted:
                raise ValueError("different kit, load app or check result")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=check.NAMES, required=True)
    parser.add_argument("--revision", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--work", type=Path, help="existing paired build directory")
    source.add_argument("--verify", type=Path, help="downloaded load ZIP")
    parser.add_argument("--digest", help="GitHub SHA-256 of load ZIP")
    parser.add_argument("--harness", help="full workflow commit")
    parser.add_argument("--record", type=Path, required=True, help="paired candidate record")
    parser.add_argument("--output", type=Path, help="fresh load app directory")
    args = parser.parse_args()
    if args.verify:
        if not args.digest or not args.harness or args.output:
            parser.error("verification needs --digest and --harness only with the kit record")
        print(json.dumps(verify(args.verify, args.digest, args.record, args.language, args.revision, args.harness)))
        raise SystemExit()
    if not args.output or args.digest or args.harness:
        parser.error("building needs --output and no verification options")
    if args.language == "blood" and any(os.environ.get(k) for k in
                                        ("BLOOD_DB", "BLOOD_STORE_BRANCH", "BLOOD_OBJ_CACHE")):
        parser.error("unset Blood store and object cache overrides first")
    qualify(args.work.resolve(strict=True), args.record, args.language, args.revision, args.output.resolve())
