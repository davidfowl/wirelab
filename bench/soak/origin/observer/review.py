"""Reproduce two specific rollout outcomes offline. Never edits an input or awards a pass."""
import argparse
import gzip
from hashlib import sha256
from importlib import import_module
from io import BytesIO
import json
from pathlib import Path
import tarfile
from zipfile import ZipFile

from evidence.server_build import trial

replay = import_module("evidence.server_build.b9923a21.rollout.replay")
run = replay.run
# GitHub artifact digest, then the collection job's digest of results.tgz.
CASES = [
    (18388774816, "17dc623b2c3d27b1de9788cca6ca2543c72ca5c8", 1,
     "724c2923c3f25dcbfdb5368dad7247429929630a5017a61f53f5d409985899df",
     "acb16fc1c7bfb191c582fc239215f9061c7e56d2ce8cbec37aff519dfed61321"),
    (18390774970, "9896414db2b47db44d8e55ba693f270f177418b0", 0,
     "5f5ffb1039256ddfb3ce6a34ae7d42d3cef97fd3ec9cfa7362fbaac29366e200",
     "dc4ce9b67e3a14934405cfced7933f6cbe429233f190a8b9a6f90b2d52d35c33"),
]


def verify(data, digest):
    if sha256(data).hexdigest() != digest:
        raise ValueError("archive digest mismatch")


def inspect(folder, artifact, commit, status, outer, inner):
    data = (folder / f"{artifact}.zip").read_bytes()
    verify(data, outer)
    with ZipFile(BytesIO(data)) as archive:
        bundle = archive.read("results.tgz")
    verify(bundle, inner)
    with tarfile.open(fileobj=BytesIO(bundle)) as tar:
        def read(name):
            return tar.extractfile("./" + name).read()

        if (read("receipt").decode().split() != ["rollout", commit, commit, str(status)]
                or int(read("exit.txt")) != status):
            raise ValueError("unexpected receipt")
        report = json.loads(read("report.json"))
        traffic = gzip.decompress(read("traffic.json.gz"))
        trace = read("switches.trace").decode()

    verify(traffic, report["traffic_sha256"])
    generations = [[], [], []]
    for point in report["samples"]:
        for i, row in enumerate(point["readings"], point["first"]):
            generations[i].append(row)
    keys = ("rss_kib", "hwm_kib", "peak_bytes")
    print(f"Artifact {artifact}, recorded exit {status}")
    for i, rows in enumerate(generations):
        print(f"Generation {i}, {len(rows)} samples, observed maxima",
              {key: max(r[key] for r in rows) for key in keys})
        for j, (a, b) in enumerate(zip(rows, rows[1:]), 1):
            if a["identity"] != b["identity"]:
                raise ValueError("different origins in one generation")
            if b["hwm_kib"] < a["hwm_kib"]:
                print(f"Generation {i}, samples {j} → {j + 1}",
                      {key: (a[key], b[key]) for key in keys}, "events", b["events"],
                      "CPU deltas", {k: b["cpu"][k] - a["cpu"][k] for k in b["cpu"]})

    # Keep the original outcome, including the first exception. A successful
    # reproduction of the failed run is still a failed measurement.
    try:
        replay.check(report, traffic, trace, status, fallback=run.RC9)
    except ValueError as error:
        if status != 1 or str(error) != "lifetime counter decreased":
            raise
        print("REJECTED by the original guard:", error)
    else:
        if status != 0:
            raise ValueError("expected the original rejection")
        print("Rollout replay passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="four original Actions ZIPs named <artifact ID>.zip")
    folder = parser.parse_args().folder
    for artifact, revision, probe in [(18321566346, run.RC9, None), (18345561612, run.RC10, run.PROBE)]:
        target = trial.selected(run.driver.BASE / revision[:8], folder / f"{artifact}.zip",
                                revision, "dotnet", "left", probe_revision=probe)
        print(artifact, target["candidate"]["archive_sha256"], target["app"])
    for case in CASES:
        inspect(folder, *case)


if __name__ == "__main__":
    main()
