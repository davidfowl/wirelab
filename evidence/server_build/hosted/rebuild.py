"""Rebuild the adapters whose SHA-256 digests were logged before nightly traffic."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
COMPILER = "64eca06fd298496edcc7b99600f6f7dbee20939b64cfa46b2c255155e76c573d"
# Source document prefix for the hosted checkout. Nothing is written there.
HOSTED = "/home/runner/work/wirelab/wirelab"


def rebuild(root, revision, language, mapping):
    # Keep the Git revision and public repository URL available to Source Link.
    subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", REPO, root], check=True)
    subprocess.run(["git", "remote", "set-url", "origin", "https://github.com/davidfowl/wirelab"],
                   cwd=root, check=True)
    subprocess.run(["git", "checkout", "-q", "--detach", revision], cwd=root, check=True)
    if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip() != revision:
        raise ValueError("checkout differs from recorded revision")
    app = root / "bench/soak"
    if language == "blood":
        compiler = Path(shutil.which("blood")).resolve()
        if sha256(compiler.read_bytes()).hexdigest() != COMPILER:
            raise ValueError("Blood compiler differs from hosted compiler")
        subprocess.run([compiler, "build", "-o", "soak"], cwd=app / "blood", check=True)
        return [app / "blood/soak"]

    if subprocess.check_output(["dotnet", "--version"], cwd=root, text=True).strip() != "11.0.101":
        raise ValueError("expected .NET SDK 11.0.101")
    args = ["dotnet", "build", "bench/soak/csharp", "-c", "Release", "--disable-build-servers"]
    if mapping != "none":
        args.append(f"-p:PathMap={root}={HOSTED}")
    if mapping == "both":
        args.extend([f"-p:HostedRoot={HOSTED}", f"-p:CustomAfterMicrosoftCommonTargets={HERE / 'Hosted.targets'}"])
    subprocess.run(args, cwd=root, check=True)
    output = app / "csharp/bin/Release/net11.0"
    return [output / name for name in ("Probe.dll", "Http11.dll")]


def compare(language, mapping):
    if language == "blood" and any(os.environ.get(k) for k in
                                   ("BLOOD_DB", "BLOOD_STORE_BRANCH", "BLOOD_OBJ_CACHE")):
        raise ValueError("unset Blood store and object cache overrides")
    records = json.loads((HERE / "jobs.json").read_text())
    if not records:
        raise ValueError("no hosted records")
    matched = True
    for record in records:
        with TemporaryDirectory() as tmp:
            for path in rebuild(Path(tmp).resolve() / "source", record["revision"], language, mapping):
                digest = sha256(path.read_bytes()).hexdigest()
                ok = digest == record["outputs"][path.name]
                print("MATCH" if ok else "DIFFER", record[language], path.name, digest, flush=True)
                matched &= ok
    return matched


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("language", choices=("blood", "dotnet"))
    parser.add_argument("--mapping", choices=("both", "compiler", "none"), help="only for .NET")
    args = parser.parse_args()
    if args.language == "blood" and args.mapping:
        parser.error("--mapping only applies to .NET")
    if not compare(args.language, args.mapping or "both"):
        raise SystemExit(1)
