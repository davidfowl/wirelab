"""Build and recheck release ZIPs inside the Azure guest."""
import csv
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from evidence.server_build import check, download, soak


def pack(source, archives, name):
    # Publish a completed ZIP only. The guest digest binds the later checks
    # to these bytes. The collector records a separate digest of the whole run.
    path = source.with_suffix(".zip")
    with ZipFile(path, "x", ZIP_DEFLATED) as archive:
        for file in sorted(source.rglob("*")):
            if file.is_file():
                archive.write(file, file.relative_to(source))
    digest = sha256(path.read_bytes()).hexdigest()
    shutil.move(path, archives / f"{name}.zip")
    (archives / f"{name}.sha256").write_text(digest + "\n")


def build(language, revision, results, work):
    archives = results / "archives"
    trees, kept = work / "build", work / "kept"
    record = work / f"{language}.json"
    args = ["--language", language, "--revision", revision]
    python = [sys.executable, "-B", "-m"]
    loopback = [sys.executable, "-B", "tools/netns.py", *python]
    subprocess.run([*python, "evidence.server_build.build", *args, "--work", trees], check=True)
    os.environ["DOTNET_PROCESSOR_COUNT"] = "4"
    with record.open("xb") as stream:
        subprocess.run([*loopback, "evidence.server_build.check", *args,
                        "--roots", trees / "left", trees / "longer-right", "--keep", kept],
                       stdout=stream, check=True)
    shutil.copy(record, kept)
    with (kept / "packages.txt").open("xb") as stream:
        subprocess.run(["dpkg-query", "-W"], stdout=stream, check=True)
    subprocess.run(["sha256sum", "--check", "SHA256SUMS"], cwd=kept, check=True)
    pack(kept, archives, language)

    previous = Path("evidence/server_build") / revision[:8] / record.name
    if previous.is_file():
        subprocess.run(["diff", previous, record], check=True)
    else:
        print("No saved record for", revision, language, flush=True)
    subprocess.run(["timeout", "-k", "30s", "3m", *loopback, "evidence.server_build.limits", *args,
                    "--root", kept, "--output", results / f"limits-{language}.json"], check=True)
    subprocess.run([*python, "unittest", "evidence.server_build.test_soak"], check=True)
    load = work / "load"
    try:
        subprocess.run(["timeout", "-k", "30s", "20m", *python, "evidence.server_build.soak", *args,
                        "--work", trees, "--record", kept / record.name, "--output", load], check=True)
    except subprocess.CalledProcessError:
        if (load / "soak.json").is_file():
            failed = results / f"failed-load-{language}"
            failed.mkdir()
            shutil.copy(load / "soak.json", failed)
        raise
    pack(load, archives, f"load-{language}")


def verify(archives, revision, harness):
    rows = []
    for language in check.NAMES:
        kit = archives / f"{language}.zip"
        load = archives / f"load-{language}.zip"
        record = archives / f"{language}.json"
        digest = kit.with_suffix(".sha256").read_text().strip()
        load_digest = load.with_suffix(".sha256").read_text().strip()
        download.verify(kit, language, revision, digest)
        with ZipFile(kit) as archive:
            record.write_bytes(archive.read(record.name))
        soak.verify(load, load_digest, record, language, revision, harness)
        # Keep the logical artifact names expected by the offline readers,
        # and the filenames expected by pairs and writer. No GitHub IDs here.
        rows.append((f"candidate-{language}.zip", kit.name, kit.stat().st_size, digest))
        rows.append((load.name, load.name, load.stat().st_size, load_digest))
    with (archives / "archives.csv").open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("name", "path", "bytes", "sha256"))
        writer.writerows(rows)


if __name__ == "__main__":
    results = Path(os.environ["RESULTS"])
    revision = os.environ["REVISION"]
    if sys.argv[1:] == ["verify"]:
        verify(results / "archives", revision, os.environ["HARNESS"])
    elif len(sys.argv) == 2 and sys.argv[1] in check.NAMES:
        with TemporaryDirectory() as folder:
            # The Bazel sandbox needs to traverse the build directory.
            Path(folder).chmod(0o755)
            build(sys.argv[1], revision, results, Path(folder))
    else:
        raise SystemExit("Expected dotnet, blood, rattle or verify")
