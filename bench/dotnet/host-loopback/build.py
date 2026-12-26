"""Build the Host-only comparison with a single Store and two pinned libraries."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
STORE = Path("comparison/boundary/csharp")
LIBRARY = Path("src/csharp/Http11")
BIN = Path("bin/Release/net11.0")
REVISION = "8ef1c4aa0f99273f19c79beb756b446330cac6e3"
LIBRARIES = {
    "before": "b80abd67a8d256ab49adcc26fba92c28e0aee05a",
    "after": "3fddb2856693638b6ca01138862d07c31d555574",
}
COMMON = ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json")


def archive(folder, revision, *paths):
    data = subprocess.check_output(["git", "archive", revision, *paths], cwd=ROOT)
    subprocess.run(["tar", "-x", "-C", folder], input=data, check=True)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_variant(work, name):
    folder = work / name
    folder.mkdir()
    archive(folder, LIBRARIES[name], "src/csharp")
    # Compile the consumer once against the earlier public API.
    project = STORE if name == "before" else LIBRARY
    if project == STORE:
        archive(folder, REVISION, STORE)
    subprocess.run(["dotnet", "build", project, "-c", "Release", "--disable-build-servers",
                    "-v:q", "-p:UseAppHost=false", f"-p:PathMap={folder}=/src"],
                   cwd=folder, check=True, timeout=300)
    return folder / project / BIN


def build(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    if any((root / name).exists() for name in (*LIBRARIES, "builds.json")):
        raise FileExistsError(f"Use a fresh output directory: {root}")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        archive(work, REVISION, "global.json")
        sdk = subprocess.check_output(["dotnet", "--version"], cwd=work, text=True).strip()
        if sdk != json.loads((work / "global.json").read_text())["sdk"]["version"]:
            raise ValueError(f"Unexpected SDK {sdk}")
        runtimes = subprocess.check_output(["dotnet", "--list-runtimes"], cwd=work, text=True)
        with ThreadPoolExecutor(2) as pool:
            jobs = {name: pool.submit(compile_variant, work, name) for name in LIBRARIES}
            sources = {name: job.result() for name, job in jobs.items()}
        hashes = {}
        for name, source in sources.items():
            dest = root / name
            dest.mkdir()
            files = {file: sources["before"] / file for file in COMMON}
            files["Http11.dll"] = source / "Http11.dll"
            for file, path in files.items():
                shutil.copyfile(path, dest / file)
            hashes[name] = {path.name: digest(path) for path in sorted(dest.iterdir())}
            if hashes[name] != {file: digest(path) for file, path in files.items()}:
                raise ValueError(f"Incorrect deployment for {name}")
        changed = {f for f, h in hashes["before"].items() if hashes["after"][f] != h}
        if changed != {"Http11.dll"}:
            raise ValueError(f"Unexpected file differences: {changed}")
        manifest = dict(store=REVISION, libraries=LIBRARIES, sdk=sdk,
                        runtimes=runtimes.splitlines(), sha256=hashes)
        (root / "builds.json").write_text(json.dumps(manifest, indent=2) + "\n")
        return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    build(parser.parse_args().root)
