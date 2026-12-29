"""Measure what TLS costs with rustls, OpenSSL and .NET, and write costs.csv and places.csv.

Every program runs once in each round, so a slow moment hits all of them. The files hold
the median round. Use a quiet machine: python3 bench/tls/run.py --rounds 5"""
import argparse
import csv
import os
from pathlib import Path
import statistics
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
RUST = HERE / "rust/target/release"
NET = HERE / "csharp/bin/Release/net11.0/TlsCost.dll"
GROUPS = ("X25519MLKEM768", "X25519")
COSTS = [[RUST / "tls-cost", library, group] for library in ("rustls-aws-lc", "openssl") for group in GROUPS]
COSTS += [[RUST / "tls-cost", "rustls-ring", "X25519"], ["dotnet", NET, "SslStream"], ["dotnet", NET, "TlsBufferSession"]]
PLACES = [(place, size) for size in ("150", "65536") for place in ("cleartext", "inside", "beside")]


def lines(command, folder, **environment):
    done = subprocess.run([*map(str, command), folder], text=True, capture_output=True, timeout=120, check=True,
                          env=dict(os.environ, **environment))
    return done.stdout.strip().split(",")


def middle(rounds, words):
    """The words that name a row, and the median of each number."""
    return rounds[0][:words] + [f"{statistics.median(map(float, column)):.1f}" if column[0] else ""
                                for column in list(zip(*rounds))[words:]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=5)
    rounds = parser.parse_args().rounds
    subprocess.run(["cargo", "build", "--release", "--locked"], cwd=HERE / "rust", check=True)
    subprocess.run(["dotnet", "build", "-c", "Release", "-v", "q"], cwd=HERE / "csharp", check=True)
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["bash", HERE / "certificates.sh", folder], check=True, capture_output=True)
        costs = [[] for _ in COSTS]
        places = [[] for _ in PLACES]
        for _ in range(rounds):
            for row, command in zip(costs, COSTS):
                got = lines(command, folder, MALLOC_ARENA_MAX="1")
                # .NET measures both ends together, so where the others have two numbers it has one.
                row.append(got if len(got) == 10 else [*got[:3], "", got[3], "", *got[4:7], ""])
            for row, (place, size) in zip(places, PLACES):
                row.append(lines([RUST / "place", place, size], folder))
    for name, head, rows in (("costs.csv", "library,group or library below,full client us,full server us,resumed client us,resumed server us,small us,64 KiB us,client KiB,server KiB", costs),
                             ("places.csv", "place,reply bytes,latency us,server CPU us", places)):
        with open(HERE / name, "w", newline="") as file:
            file.write(head + "\n")
            for row in rows:
                csv.writer(file, lineterminator="\n").writerow(middle(row, 2))
        print((HERE / name).read_text())


if __name__ == "__main__":
    main()
