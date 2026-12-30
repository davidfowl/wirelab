"""Verify a downloaded release-build ZIP against the chosen commit without running its programs."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import check, coverage


def kit_inputs(revision):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("expected the full candidate commit ID")
    names = [*coverage.INPUTS.values(), "upgrade_fields.py"]
    return {name: subprocess.check_output(["git", "show", f"{revision}:conformance/{name}"],
                                          cwd=check.ROOT) for name in names}


def layout(language):
    """Inventory for one root, including copies hidden by a per-basename hash."""
    yield "server-report.json"
    if language == "dotnet":
        for name, project in check.dotnet.PROJECTS.items():
            folder = Path(project) / check.dotnet.OUTPUT
            for suffix in (".dll", ".pdb", ".deps.json"):
                yield str(folder / (name + suffix))
            if name != "Http11":
                for file in ("Http11.dll", "Http11.pdb", name + ".runtimeconfig.json"):
                    yield str(folder / file)
    else:
        for name in check.BINARIES[language]:
            yield name
            if language == "rattle":
                yield name + ".verdict"


@contextmanager
def verified_builds(path, language, revision, digest):
    """Expose both checked roots and the candidate kit only within this scope."""
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("download differs from the GitHub artifact digest")
    with ZipFile(BytesIO(data)) as archive, TemporaryDirectory() as tmp:
        root = Path(tmp)
        names = [entry.filename for entry in archive.infolist() if not entry.is_dir()]
        metadata = {"SHA256SUMS", "packages.txt", f"{language}.json"}
        prefixes = ("", "longer-right/")
        files = list(layout(language))
        expected = metadata | {prefix + name for prefix in prefixes for name in files}
        if len(names) != len(expected) or set(names) != expected:
            raise ValueError("unexpected candidate archive inventory")
        record = json.loads(archive.read(f"{language}.json"))
        if (record.get("revision"), record.get("language"), record.get("roots")) != (revision, language, 2):
            raise ValueError("unexpected revision, language or build count")
        if not archive.read("packages.txt").strip():
            raise ValueError("missing host package list")

        # Build the expected file list from the output layout, never from
        # SHA256SUMS. Report bytes can differ even when coverage agrees.
        kit = root / "conformance"
        kit.mkdir()
        for file, content in kit_inputs(revision).items():
            (kit / file).write_bytes(content)
        sums = []
        for prefix in prefixes:
            build = root / prefix
            for name in files:
                content = archive.read(prefix + name)
                sums.append(f"{sha256(content).hexdigest()}  {prefix}{name}")
                target = build / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                # Restore the mode expected by outputs(). No program runs.
                if name in check.BINARIES.get(language, ()):
                    target.chmod(0o700)
            try:
                if check.outputs(build, language, revision) != record["files"]:
                    raise ValueError(f"outputs differ in {prefix or 'first build'}")
                report = json.loads((build / "server-report.json").read_bytes())
                if coverage.validate(root, report, check.NAMES[language]) != record["serverChecks"]:
                    raise ValueError("coverage differs from the candidate record")
            except (KeyError, OSError) as exc:
                raise ValueError("incomplete candidate evidence") from exc
        if sorted(sums) != sorted(archive.read("SHA256SUMS").decode().splitlines()):
            raise ValueError("unexpected checksum list")
        yield root, record


def verify(path, language, revision, digest, *, stage=None):
    with verified_builds(path, language, revision, digest) as (root, record):
        if stage is not None:
            # Copy only verified programs and their dependencies. Each language
            # contributes to one fresh tree for the cross-library checks.
            for name in check.output_paths(root, language):
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / name, target)
        return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    parser.add_argument("--language", choices=check.NAMES, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--digest", required=True, help="GitHub artifact SHA-256, with or without sha256: prefix")
    args = parser.parse_args()
    result = verify(args.zip, args.language, args.revision, args.digest.removeprefix("sha256:"))
    print(json.dumps(result, indent=2))
