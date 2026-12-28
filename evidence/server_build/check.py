"""Compare two trusted build trees and exercise the actual server artifacts in each."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile

from evidence.dotnet_build import check as dotnet

ROOT = Path(__file__).resolve().parents[2]
NAMES = {"dotnet": ".NET 11", "blood": "Blood", "rattle": "Native Rattle"}
SOURCES = {
    "dotnet": ["src/csharp", "examples/csharp", "tests/library/csharp", "comparison/boundary/csharp",
               "global.json", "Directory.Build.props", "scripts/build-dotnet.sh"],
    "blood": ["*.blood"],
    "rattle": ["src/rattle"],
}
BINARIES = {
    "blood": ["examples/blood/hello", "tests/library/blood/checks", "comparison/boundary/blood/store"],
    "rattle": ["src/rattle/bazel-bin/" + name for name in ("hello", "handler_checks", "store")],
}


def archive(language, revision):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("provide a full commit ID")
    commit = subprocess.check_output(["git", "rev-parse", "--verify", revision + "^{commit}"], cwd=ROOT)
    if commit.decode().strip() != revision:
        raise ValueError("expected a commit")
    return subprocess.check_output(["git", "archive", revision, "--", "conformance", *SOURCES[language]], cwd=ROOT)


def inputs(source):
    with tarfile.open(fileobj=io.BytesIO(source)) as tar:
        return {item.name: hashlib.sha256(tar.extractfile(item).read()).hexdigest()
                for item in tar if item.isfile()}


def inspect(root, language, revision, expected):
    for name, digest in expected.items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"input differs from Git: {name}")
    for path in (root / "conformance").rglob("*"):
        if path.is_file() and str(path.relative_to(root)) not in expected:
            raise ValueError(f"extra conformance file: {path.name}")
    if language == "dotnet":
        artifacts = dotnet.artifacts(root)
        for project in dotnet.PROJECTS:
            if revision.encode() not in artifacts[project + ".dll"]:
                raise ValueError(f"{project} missing source revision")
        return dotnet.hashes(artifacts)
    files = {}
    for name in BINARIES[language]:
        exe = root / name
        data = exe.read_bytes()
        if not data or not os.access(exe, os.X_OK):
            raise ValueError(f"expected executable: {name}")
        if language == "rattle":
            verdict = exe.with_suffix(".verdict")
            if exe.samefile(verdict) or verdict.read_bytes() != data:
                raise ValueError(f"expected a separate matching verdict: {name}")
        files[name] = hashlib.sha256(data).hexdigest()
    return files


def gate(root, language):
    from .coverage import validate

    name = NAMES[language]
    print(f"Testing {name} in {root.name}", file=sys.stderr, flush=True)
    result = subprocess.run([sys.executable, "-B", "conformance/suite.py", "conformance/project.json",
                             "--servers-only", name], cwd=root, stdout=subprocess.PIPE, timeout=1200)
    (root / "server-report.json").write_bytes(result.stdout)
    result.check_returncode()
    return validate(root, json.loads(result.stdout), name)


def compare(language, revision, roots):
    left, right = roots
    if left.samefile(right):
        raise ValueError("need two distinct roots")
    expected = inputs(archive(language, revision))
    files = inspect(left, language, revision, expected)
    if files != inspect(right, language, revision, expected):
        raise ValueError("build outputs differ")
    if language == "dotnet":
        paths = [p.relative_to(left) for project in dotnet.PROJECTS.values()
                 for p in (left / project / dotnet.OUTPUT).iterdir()]
    else:
        paths = list(files)
        if language == "rattle":
            paths.extend(name + ".verdict" for name in files)
    for path in paths:
        if (left / path).samefile(right / path):
            raise ValueError(f"both roots use the same file: {path}")
    checks = []
    for root in roots:
        if inspect(root, language, revision, expected) != files:
            raise ValueError("outputs changed before testing")
        checks.append(gate(root, language))
        if inspect(root, language, revision, expected) != files:
            raise ValueError("outputs changed during testing")
    if checks[0] != checks[1]:
        raise ValueError("different server coverage")
    return dict(revision=revision, language=language, roots=len(roots), files=files, serverChecks=checks[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=NAMES, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--roots", type=Path, nargs=2, required=True)
    args = parser.parse_args()
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        parser.error("the socket checks require Python assertions")
    print(json.dumps(compare(args.language, args.revision, args.roots), indent=2))
