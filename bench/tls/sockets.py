"""What TLS costs a small C# server over loopback, done four ways.

Run apart.py first, which builds everything. The server has one processor and the clients the
others, so that it is never idle. python3 bench/tls/sockets.py --rounds 3 takes two minutes."""
import argparse
import csv
import os
from pathlib import Path
import statistics
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
KINDS = {"clear": "No TLS", "stream": "SslStream", "session": "TlsBufferSession", "rustls": "rustls from C#"}
CASES = ((150, "reuse"), (65536, "reuse"), (150, "new"), (150, "resume"))


def load(port, kind, size, seconds, how, folder, processors):
    command = ["taskset", "-c", processors, HERE / "rust/target/release/load", port, "clear" if kind == "clear" else "tls", str(size), "48", str(seconds), how, folder]
    return int(subprocess.run(command, capture_output=True, text=True, check=True, timeout=20).stdout.split()[0])


def trial(kind, size, how, folder, processors):
    """CPU microseconds of the server for one request."""
    server = subprocess.Popen(["taskset", "-c", processors[0], "dotnet", HERE / "csharp/bin/Release/net11.0/TlsCost.dll", "serve", folder, kind, str(size)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    def cpu():
        server.stdin.write("\n")
        server.stdin.flush()
        return float(server.stdout.readline().split()[0])
    try:
        port = server.stdout.readline().strip()
        load(port, kind, size, 1, how, folder, ",".join(processors[1:]))
        before = cpu()
        count = load(port, kind, size, 1.2, how, folder, ",".join(processors[1:]))
        return (cpu() - before) / count
    finally:
        server.kill()
        server.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    rounds = parser.parse_args().rounds
    processors = [str(number) for number in sorted(os.sched_getaffinity(0))]
    got = {(size, how, kind): [] for size, how in CASES for kind in KINDS}
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["bash", HERE / "certificates.sh", folder], check=True, capture_output=True)
        for number in range(rounds):
            for size, how, kind in list(got) if number % 2 == 0 else reversed(list(got)):
                got[size, how, kind].append(trial(kind, size, how, folder, processors))
    with open(HERE / "sockets.csv", "w", newline="") as file:
        out = csv.writer(file, lineterminator="\n")
        out.writerow(["TLS", "reply bytes", "connection", "server CPU us", "lowest", "highest"])
        for (size, how, kind), values in got.items():
            out.writerow([KINDS[kind], size, how, *(f"{value:.1f}" for value in (statistics.median(values), min(values), max(values)))])
    print((HERE / "sockets.csv").read_text())


if __name__ == "__main__":
    main()
