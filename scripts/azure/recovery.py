"""Select one reviewed C# origin and check the guest's recovery inputs."""
import csv
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
from zipfile import ZipFile

from evidence.server_build import edge, soak
from .lifecycle import require

BASE = Path("evidence/server_build")
RC10 = "b9923a213f3c5b19a75e137ca252a088fd195573"
WRITER = "65a2276205b3ba8774af704f70c7cc923979a944"


def select(revision):
    require(re.fullmatch("[0-9a-f]{40}", revision), "Expected a full candidate commit")
    records = BASE / revision[:8]
    require((records / "dotnet.json").is_file(), "Missing C# candidate records")
    if revision == RC10:
        target = edge.select_probe(records, revision, WRITER)
        index, name = records / "resources/archives.csv", "writer-half-load.zip"
    else:
        target = edge.select(records, "dotnet", revision)
        index, name = records / "archives.csv", "load-dotnet.zip"
    record = target.record
    require(re.fullmatch("[0-9a-f]{40}", record["harness"]) and
            record.get("outcome_args") == [*record["route_args"], "--outcomes"],
            "Expected a checked C# load application with outcome reporting")
    require(set(record["files"]) == {str(p) for p in soak.paths("dotnet")} and
            all(re.fullmatch("[0-9a-f]{64}", value) for value in record["files"].values()),
            "Invalid C# file inventory")
    with index.open() as file:
        row, = [r for r in csv.DictReader(file) if r["name"] == name]
    require(row["sha256"] == target.digest and
            all(re.fullmatch("[1-9][0-9]*", row[key]) for key in ("run", "artifact", "bytes")),
            "Invalid C# archive receipt")
    lines = (records / "interop/SHA256SUMS").read_text().splitlines()
    nginx, = [line.split()[0] for line in lines if line.endswith("  peers/nginx/objs/nginx")]
    require(re.fullmatch("[0-9a-f]{64}", nginx), "Invalid nginx digest")
    if row.get("container_sha256"):
        require(re.fullmatch("[0-9a-f]{64}", row["container_sha256"]) and
                0 < int(row["bytes"]) <= 256 * 1024 * 1024, "Invalid candidate bundle record")
    return target, row, nginx


def inputs(revision):
    _, row, _ = select(revision)
    return {"LOAD_ZIP": row}


def unpack(path, row, revision):
    """Read one approved ZIP from an Azure candidate receipt, without extracting paths."""
    limit = 256 * 1024 * 1024
    require(path.stat().st_size <= limit + 1024 * 1024 and
            edge.fingerprint(path) == row["container_sha256"], "Wrong outer artifact")
    app = receipt = None
    with ZipFile(path) as bundle:
        require(bundle.namelist() == ["results.tgz"] and
                bundle.getinfo("results.tgz").file_size <= limit, "Unexpected Azure artifact")
        with bundle.open("results.tgz") as data, tarfile.open(fileobj=data, mode="r|gz") as tar:
            for entry in tar:
                require(tar.offset <= 4 * limit, "Candidate archive too large")
                if entry.name == "./archives/load-dotnet.zip":
                    require(app is None and entry.isfile() and entry.size == int(row["bytes"]),
                            "Invalid inner archive")
                    app = tar.extractfile(entry).read()
                if entry.name == "./receipt":
                    require(receipt is None and entry.isfile() and entry.size <= 128, "Invalid receipt")
                    receipt = tar.extractfile(entry).read().decode("ascii").split()
    require(receipt is not None and len(receipt) == 4 and receipt[0] == "candidate"
            and receipt[1:] == [select(revision)[0].record["harness"], revision, "0"],
            "Missing or unsuccessful candidate receipt")
    require(app is not None, "Missing load application")
    path.write_bytes(app)  # prepare() checks the independently recorded inner digest next.


def prepare(revision, archive, nginx, results):
    target, row, digest = select(revision)
    require(archive.stat().st_size == int(row["bytes"]) and edge.fingerprint(archive) == target.digest,
            "Wrong C# archive on guest")
    require(edge.fingerprint(nginx) == digest, "Wrong nginx on guest")
    # The original observers read load/dotnet.json and a load-dotnet.zip row.
    # Give them a private copy in that format, retaining the source receipt.
    records = results / "records"
    records.mkdir()
    (records / "load").mkdir()
    (records / "interop").mkdir()
    shutil.copyfile(target.kit, records / "dotnet.json")
    shutil.copyfile(target.kit.parent / "interop/SHA256SUMS", records / "interop/SHA256SUMS")
    (records / "load/dotnet.json").write_text(json.dumps(target.record, indent=2) + "\n")
    with (records / "archives.csv").open("x", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=row.keys())
        writer.writeheader()
        writer.writerow(dict(row, name="load-dotnet.zip"))
    (results / "archive.json").write_text(json.dumps(row, indent=2) + "\n")


if __name__ == "__main__":
    env = os.environ
    prepare(env["REVISION"], Path(env["LOAD_ZIP"]), Path(env["NGINX"]), Path(env["RESULTS"]))
