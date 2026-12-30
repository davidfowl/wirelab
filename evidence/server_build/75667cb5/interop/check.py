"""Check the recorded coverage, or verify the files before and after a proxy run."""
import argparse
import csv
from hashlib import sha256
from itertools import product
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
NAMES = (".NET 11", "Blood", "Native Rattle")
PROXIES = ("Go", "nginx")
SIZE = 262171


def verify_inputs(tree):
    def verify(path, expected):
        if sha256((tree / path).read_bytes()).hexdigest() != expected:
            raise ValueError(f"unexpected binary: {path}")
        print(expected, path, sep="  ")

    for language in ("dotnet", "blood", "rattle"):
        record = json.loads((HERE.parent / f"{language}.json").read_text())
        if record["revision"] != "75667cb571a8f8fa99d47833510e2714583e484d":
            raise ValueError("wrong release candidate")
        files = record["files"]
        if language == "dotnet":
            for directory, app in (("examples", "Example"), ("tests/library", "Checks")):
                for name in sorted(files):
                    if name.startswith((app + ".", "Http11.")) and name != "Http11.deps.json":
                        verify(f"{directory}/csharp/bin/Release/net11.0/{name}", files[name])
        else:
            for name in sorted(files):
                if name.endswith("/store"):
                    continue
                verify(name, files[name])
                if language == "rattle":
                    verify(name + ".verdict", files[name])
    baseline = HERE.parents[1] / "819e2e5d/interop/SHA256SUMS"
    hashes = {path: digest for digest, path in (line.split(maxsplit=1) for line in baseline.read_text().splitlines())}
    for proxy in ("peers/go-proxy", "peers/nginx/objs/nginx"):
        verify(proxy, hashes[proxy])


def coverage(rows):
    # Rattle counts input bytes internally and has no early-FIN mode.
    required = {(trial, proxy, origin, client, mode)
                for trial, proxy, origin, client, mode in
                product(("1", "2", "3"), PROXIES, NAMES, NAMES, ("count", "stdin"))
                if mode == "count" or client != "Native Rattle"}
    complete = {key: 0 for key in product(PROXIES, ("count", "stdin"))}
    for trial, proxy, origin, client, mode, expected, received in rows:
        key = trial, proxy, origin, client, mode
        if key not in required:
            raise ValueError(f"unexpected or duplicate row: {key}")
        required.remove(key)
        if int(expected) != SIZE or not 0 <= int(received) <= SIZE:
            raise ValueError(f"invalid byte count: {key}")
        if int(received) == SIZE:
            complete[proxy, mode] += 1
        elif mode == "count":
            raise ValueError(f"short counted echo: {key}")
    if required:
        raise ValueError(f"missing row: {min(required)}")
    return complete


def check(folder):
    if (folder / "connect.csv").read_bytes() != (ROOT / "comparison/connect/results.csv").read_bytes():
        raise ValueError("CONNECT differed from the recorded expectations")
    with (folder / "upgrade.csv").open(newline="") as stream:
        reader = csv.reader(stream)
        if next(reader) != "trial,proxy,origin,client,finish,expected,received".split(","):
            raise ValueError("unexpected Upgrade columns")
        totals = coverage(reader)
    print("33 CONNECT results match")
    for proxy in PROXIES:
        print(proxy, f"{totals[proxy, 'count']}/27 counted, {totals[proxy, 'stdin']}/18 early FIN complete")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, help="check RC2 programs, verdicts and RC1 proxies in this tree")
    parser.add_argument("--results", type=Path, default=HERE)
    args = parser.parse_args()
    if args.inputs:
        verify_inputs(args.inputs)
    else:
        check(args.results)
