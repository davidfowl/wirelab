"""Where does the time of SslStream go? The same work with one thing changed at a time.

It needs what README.md says to build first, and about two minutes on a quiet machine:
python3 bench/tls/apart.py --rounds 3"""
import argparse
import csv
import os
from pathlib import Path
import resource
import statistics
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
RUST = HERE / "rust/target"
NET = HERE / "csharp/bin/Release/net11.0"
NAMES = ("SslStream", "SslStream, server context kept", "SslStream, read after write", "TlsBufferSession", "rustls from C#")


def build(work):
    """Everything that is not in a package: rustls for C#, and OpenSSL 4.1 as .NET wants to find it."""
    subprocess.run(["cargo", "build", "--release", "--locked"], cwd=HERE / "rust", check=True)
    subprocess.run(["cargo", "build", "--release", "--locked", "--bin", "tls-cost", "--target-dir", RUST / "system"], cwd=HERE / "rust", check=True,
                   env=dict(os.environ, OPENSSL_NO_VENDOR="1"))
    subprocess.run(["dotnet", "build", "-c", "Release", "-v", "q"], cwd=HERE / "csharp", check=True)
    native = HERE / "blood/native"
    subprocess.run(["cc", "-O2", "-w", "-shared", "-fPIC", f"-I{native}", "-o", NET / "libwrustls.so", HERE / "csharp/rustls.c",
                    native / "librustls_ffi.a", "-Wl,--exclude-libs,ALL", "-lm"], check=True)
    parts = max((RUST / "release/build").rglob("libssl.a"), key=lambda path: path.stat().st_mtime).parent
    subprocess.run(["cc", "-shared", "-o", work / "libssl.so.4", "-Wl,-soname,libssl.so.4", "-Wl,-Bsymbolic", "-Wl,--whole-archive",
                    parts / "libssl.a", parts / "libcrypto.a", "-Wl,--no-whole-archive"], check=True)
    subprocess.run(["blood", "build", "-o", "cost", "--release"], cwd=HERE / "blood_tls", check=True)


def program(command, folder, **environment):
    done = subprocess.run([*map(str, command), folder], text=True, capture_output=True, timeout=120, check=True,
                          env=dict(os.environ, MALLOC_ARENA_MAX="1", **environment))
    return done.stdout.strip().split(",")


def net(name, folder, **environment):
    values = [float(value) for value in program(["dotnet", NET / "TlsCost.dll", name], folder, **environment)[-5:]]
    if name == "rustls from C#":
        values[1] = None  # its server hands out no tickets here
    return values


def plain(binary, library, folder):
    v = [float(value) for value in program([binary, library, "X25519"], folder)[2:]]
    return [v[0] + v[1], v[2] + v[3], v[4], v[5], v[6] + v[7]]


def blood(folder):
    """Blood's TLS has no clock for its own CPU, so take two runs and count what the longer one adds."""
    def cpu(work, count):
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        subprocess.run([HERE / "blood_tls/cost", work, str(count), folder, str(int(time.time()))], check=True, timeout=60)
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        return after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
    shake, small, big = [(cpu(work, count) - cpu(work, 1)) / count * 1e6 for work, count in (("shake", 1500), ("small", 300_000), ("big", 4000))]
    return [shake, None, small, big, None]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    rounds = parser.parse_args().rounds
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        build(work)
        subprocess.run(["bash", HERE / "certificates.sh", folder], check=True, capture_output=True)
        newer = {"DOTNET_OPENSSL_VERSION_OVERRIDE": "4", "LD_LIBRARY_PATH": folder}
        rows = {name: lambda name=name: net(name, folder) for name in NAMES}
        rows |= {"SslStream on OpenSSL 4.1": lambda: net("SslStream", folder, **newer),
                 "plain OpenSSL of the system": lambda: plain(RUST / "system/release/tls-cost", "openssl", folder),
                 "plain OpenSSL 4.1": lambda: plain(RUST / "release/tls-cost", "openssl", folder),
                 "plain rustls": lambda: plain(RUST / "release/tls-cost", "rustls-aws-lc", folder),
                 "Blood's own TLS": lambda: blood(folder)}
        got = {name: [] for name in rows}
        os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
        for _ in range(rounds):
            for name, measure in rows.items():
                got[name].append(measure())
    with open(HERE / "apart.csv", "w", newline="") as file:
        out = csv.writer(file, lineterminator="\n")
        out.writerow(["both ends together", "full us", "resumed us", "small us", "64 KiB us", "idle KiB", "lowest full us", "highest full us"])
        for name, values in got.items():
            full = [value[0] for value in values]
            out.writerow([name, *("" if column[0] is None else f"{statistics.median(column):.2f}" for column in zip(*values)), f"{min(full):.0f}", f"{max(full):.0f}"])
    print((HERE / "apart.csv").read_text())


if __name__ == "__main__":
    main()
