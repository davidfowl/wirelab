"""Build the .NET server kit in separate roots and verify the exact outputs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/build-dotnet.sh"
PROJECTS = {"Http11": "src/csharp/Http11", "Checks": "tests/library/csharp",
            "Example": "examples/csharp", "Store": "comparison/boundary/csharp"}
OUTPUT = Path("bin/Release/net11.0")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root, revision):
    root.mkdir()
    archive = subprocess.check_output(["git", "archive", revision, "global.json", "src/csharp",
                                       "tests/library/csharp", "examples/csharp",
                                       "comparison/boundary/csharp", "conformance"], cwd=ROOT)
    subprocess.run(["tar", "-xf", "-"], cwd=root, input=archive, check=True)


def environment(root):
    home = root / ".build"
    home.mkdir()
    return dict(os.environ, DOTNET_CLI_HOME=str(home), DOTNET_NOLOGO="1",
                DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_SKIP_FIRST_TIME_EXPERIENCE="1",
                NUGET_PACKAGES=str(home / "packages"), NUGET_HTTP_CACHE_PATH=str(home / "http"),
                TMPDIR=str(home))


def artifacts(root):
    result = {}
    for name, project in PROJECTS.items():
        folder = root / project / OUTPUT
        expected = {name + suffix for suffix in (".dll", ".pdb", ".deps.json")}
        if name != "Http11":
            expected.update({"Http11.dll", "Http11.pdb", name + ".runtimeconfig.json"})
        require({p.name for p in folder.iterdir()} == expected, f"unexpected outputs for {name}")
        for file in sorted(expected):
            data = (folder / file).read_bytes()
            require(data, f"empty {file}")
            if file in result:
                require(data == result[file], f"{name} uses a different {file}")
            else:
                result[file] = data
    return result


def packages(work, revision):
    """Download what the projects ask for, once. The pinned SDK sets each version."""
    root = work / "packages"
    snapshot(root, revision)
    env = environment(root)
    for project in PROJECTS.values():
        done = subprocess.run(["dotnet", "restore", project, "-v:q", "--disable-build-servers"], cwd=root, env=env,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=420)
        if done.returncode:
            raise RuntimeError(done.stdout[-3000:])
    folder = Path(env["NUGET_PACKAGES"])
    folder.mkdir(exist_ok=True)
    return folder, {f"{p.parent.parent.name} {p.parent.name}": digest(p.read_bytes()) for p in sorted(folder.glob("*/*/*.nupkg"))}


def build(work, revision, variant, feed):
    root = work / variant
    snapshot(root, revision)
    env = environment(root)
    print("Building", variant, file=sys.stderr, flush=True)
    if variant == "altered":
        source = root / "examples/csharp/Program.cs"
        original = source.read_text()
        require(original.count("Hello World!") == 1, "unexpected example response")
        source.write_text(original.replace("Hello World!", "Hello World?"))
    script = SCRIPT.read_text()
    if variant.startswith("unmapped"):
        option = '-p:PathMap="$root=/_/wirelab"'
        require(script.count(option) == 1, "missing path map")
        script = script.replace(option, "-p:PathMap=")
    result = subprocess.run(["bash", "-s", "--", revision, str(feed)], cwd=root, env=env, input=script,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=420)
    if result.returncode:
        raise RuntimeError(result.stdout[-3000:])
    files = artifacts(root)
    for name in PROJECTS:
        require(revision.encode() in files[name + ".dll"], f"{name} missing source revision")
    # Quiet builds repeat diagnostics in the summary. Show each warning once.
    warnings = sorted({line.replace(str(root), "/_/wirelab") for line in result.stdout.splitlines()
                       if ": warning " in line})
    if variant == "left":
        for warning in warnings:
            print(warning, file=sys.stderr)
    print("Built", variant, "warnings", len(warnings), file=sys.stderr, flush=True)
    return files


def hashes(files):
    return {name: digest(data) for name, data in sorted(files.items())}


def compare(work, revision):
    variants = ["left", "longer-right", "unmapped-a", "unmapped-longer-b", "altered"]
    feed, needed = packages(work, revision)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda v: build(work, revision, v, feed), variants))
    left, right, before, after, altered = results
    require(left == right, f"mapped builds differ: {[k for k in left if left[k] != right[k]]}")
    unmapped = sorted(k for k in before if before[k] != after[k])
    changed = sorted(k for k in left if left[k] != altered[k])
    for name in PROJECTS:
        for suffix in (".dll", ".pdb"):
            require(name + suffix in unmapped, f"missing path control for {name}{suffix}")
    require(changed == ["Example.dll", "Example.pdb"], f"unexpected source control: {changed}")
    return dict(revision=revision, recipeSha256=digest(SCRIPT.read_bytes()), packages=needed, files=hashes(left),
                differentWithoutMap=unmapped, differentWithChangedResponse=changed)


PROFILES = {"server": ("Example", 297), "storage": ("Example", 28), "stream": ("Checks", 11),
            "admission": ("Checks", 4), "pressure": ("Store", 10), "shutdown": ("Checks", 24)}
PROBES = {"requestBodies": ("--request-body", 48), "serverHandoffs": ("--server-handoff", 3486)}
NAME = ".NET 11"
INPUTS = {"manifestSha256": "project.json", "vectorsSha256": "cases.json",
          "suiteSha256": "suite.py", "observerSha256": "run.py",
          "requestBodySha256": "request_body.py", "serverHandoffSha256": "server_handoff.py",
          "shutdownSha256": "shutdown.py"}


def command(name, *args):
    return ["dotnet", str(Path(PROJECTS[name]) / OUTPUT / (name + ".dll")), *args]


def validate(root, report):
    kit = root / "conformance"
    for key, file in INPUTS.items():
        require(digest((kit / file).read_bytes()) == report[key], f"unexpected {file}")
    cases = json.loads((kit / "cases.json").read_bytes())["cases"]
    require(list(report["candidates"]) == [NAME] and report["required"] == sorted(PROFILES),
            "wrong server selection")
    require(report["failedProfiles"] == 0 and report["passedSchedules"] == sum(n for _, n in PROFILES.values()),
            "incomplete server run")
    counts = {}
    for row in report["candidates"][NAME]:
        profile = row["profile"]
        if profile not in PROFILES:
            require(row["status"] == "untested", f"unexpected profile {profile}")
            continue
        name, expected = PROFILES[profile]
        args = ["--shutdown"] if profile == "shutdown" else []
        require(row["command"] == command(name, *args), f"wrong {profile} binary")
        require(profile not in counts and row["status"] == "passed" and not row["untested"]
                and row["passedSchedules"] == expected, f"incomplete {profile}")
        results = row["results"]
        require([r["id"] for r in results] == [c["id"] for c in cases if c["id"].startswith(profile + ".")]
                and all(r["passed"] is True and r["schedules"] > 0 for r in results)
                and sum(r["schedules"] for r in results) == expected, f"missing {profile} cases")
        counts[profile] = expected
    require(counts.keys() == PROFILES.keys(), "missing server profile")
    for key, (arg, expected) in PROBES.items():
        probe = report[key][NAME]
        require(probe["command"] == command("Checks", arg) and probe["status"] == "passed"
                and probe["passedSchedules"] == expected, f"incomplete {key}")
        counts[key] = expected
    return {"schedules": counts, "inputs": {file: report[k] for k, file in INPUTS.items()}}


def gate(root, expected):
    require(hashes(artifacts(root)) == expected, "outputs changed before testing")
    print("Testing", root.name, file=sys.stderr, flush=True)
    result = subprocess.run([sys.executable, "-B", "conformance/suite.py", "conformance/project.json",
                             "--servers-only", NAME], cwd=root, stdout=subprocess.PIPE, timeout=1200)
    (root / "server-report.json").write_bytes(result.stdout)
    result.check_returncode()
    require(hashes(artifacts(root)) == expected, "outputs changed during testing")
    return validate(root, json.loads(result.stdout))


def tested_library(root, record):
    """Locate the library only after matching the saved kit and its local server report."""
    require(hashes(artifacts(root)) == record["files"], "kit differs from recorded build")
    report = json.loads((root / "server-report.json").read_bytes())
    require(validate(root, report) == record["serverChecks"], "different server coverage")
    return root / PROJECTS["Checks"] / OUTPUT / "Http11.dll"


def run(work, revision, servers):
    result = compare(work, revision)
    if servers:
        a, b = [gate(work / folder, result["files"]) for folder in ("left", "longer-right")]
        require(a == b, "different conformance coverage")
        result["serverChecks"] = a
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD", help="trusted local Git revision to build")
    parser.add_argument("--servers", action="store_true", help="also check the two matched builds on loopback")
    parser.add_argument("--keep", type=Path, help="new directory for the builds and full reports")
    options = parser.parse_args()
    commit = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                      options.revision + "^{commit}"], cwd=ROOT, text=True).strip()
    if options.keep:
        options.keep.mkdir()
        run(options.keep.resolve(), commit, options.servers)
    else:
        with TemporaryDirectory() as directory:
            run(Path(directory), commit, options.servers)
