"""Compare the two directions of upgraded connections on local reverse proxies."""
import argparse
from contextlib import contextmanager
import csv
import errno
import hashlib
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

from conformance.echo_relay import GRANT, TIMEOUT, verify
from tests.interop import server
from tests.library.handoff import CLIENTS, DATA, RATTLE

FRONT, BACK = 18243, 18244
BATCH = ["HEAD /1 404", "GET /2 404", "GET /handoff 101"]
HERE = Path(__file__).resolve().parent


def trace_rows(trace, expected):
    rows = [row.split(" ", 1) for row in trace.read_text().splitlines()]
    if [event for _, event in rows] != expected or len({key for key, _ in rows}) != 1:
        raise ValueError(f"expected {expected!r} on one client connection, saw {rows!r}")


@contextmanager
def proxy(name, binary, back, expected):
    with TemporaryDirectory() as directory:
        prefix = Path(directory)
        trace = prefix / "trace"
        if name == "nginx":
            (prefix / "logs").mkdir()
            conf = (HERE / "nginx.conf").read_text()
            (prefix / "nginx.conf").write_text(conf.replace("FRONT", str(FRONT)).replace("BACK", str(back)))
            command = [str(binary), "-p", directory + "/", "-c", "nginx.conf"]
        else:
            command = [str(binary), str(FRONT), str(back), str(trace)]
        with server(command, FRONT) as process:
            yield
            if process.poll() is not None:
                raise RuntimeError(f"{name} exited during trial")
        trace_rows(trace, expected)


def head(reader, first):
    start = reader.readline(8192)
    if not start.startswith(first) or not start.endswith(b"\r\n"):
        raise ValueError(f"unexpected start line {start!r}")
    fields = []
    while (line := reader.readline(8192)) != b"\r\n":
        if not line.endswith(b"\r\n") or len(fields) >= 100:
            raise ValueError("incomplete proxy head")
        fields.append(line.lower())
    if b"upgrade: fixture/1\r\n" not in fields or b"connection: upgrade\r\n" not in fields:
        raise ValueError(f"unexpected negotiation {fields!r}")


def after_fin(name, binary):
    # An independent origin holds its reply until it observes the client's
    # EOF through the proxy. No scheduler delay determines this ordering.
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        with proxy(name, binary, listener.getsockname()[1], BATCH[-1:]):
            with socket.create_connection(("127.0.0.1", FRONT), TIMEOUT) as client, client.makefile("rb") as down:
                client.sendall(b"GET /handoff HTTP/1.1\r\nHost: localhost\r\n"
                               b"Connection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n")
                with listener.accept()[0] as origin, origin.makefile("rb") as up:
                    origin.settimeout(TIMEOUT)
                    head(up, b"GET /handoff HTTP/1.1\r\n")
                    origin.sendall(GRANT)
                    head(down, b"HTTP/1.1 101 ")
                    client.sendall(b"\x00\xff")
                    client.shutdown(socket.SHUT_WR)
                    verify(b"\x00\xff", up.read(3))
                    try:
                        origin.sendall(b"OK")
                        origin.shutdown(socket.SHUT_WR)
                    except OSError as error:
                        if error.errno not in (errno.EPIPE, errno.ECONNRESET, errno.ENOTCONN):
                            raise
                        print(name, "origin after EOF", error, file=sys.stderr)
                    result = down.read(3)
                    if result not in (b"", b"OK"):
                        raise ValueError(f"unexpected post-FIN bytes {result!r}")
                    return result


def exchange(name, binary, client, counted):
    cmd = [*CLIENTS[client], "--handoff", "batch-upgrade", str(FRONT)]
    if counted and client != "Native Rattle":
        cmd.append(str(len(DATA)))
    with proxy(name, binary, BACK, BATCH):
        proc = subprocess.run(cmd, input=DATA, capture_output=True, timeout=15)
    if proc.returncode:
        raise RuntimeError((cmd, proc.returncode, proc.stderr[:400]))
    if counted:
        verify(DATA, proc.stdout)
    elif not DATA.startswith(proc.stdout):
        raise ValueError("half-close comparison returned a non-prefix")
    return len(proc.stdout)


def identify(path):
    print(hashlib.sha256(path.read_bytes()).hexdigest(), path, file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go-proxy", type=Path, required=True)
    parser.add_argument("--nginx", type=Path, required=True)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("expected positive trial count")
    if RATTLE.read_bytes() != RATTLE.with_suffix(".verdict").read_bytes():
        raise ValueError("Rattle executable differs from its verdict")
    for command in CLIENTS.values():
        identify(Path(command[-1]))
    identify(Path(CLIENTS[".NET 11"][-1]).with_name("Http11.dll"))
    proxies = {"Go": args.go_proxy.resolve(), "nginx": args.nginx.resolve()}
    for name, path in proxies.items():
        version = [str(path), "-v"] if name == "nginx" else ["go", "version", str(path)]
        subprocess.run(version, check=True, stdout=sys.stderr)
        identify(path)
        print(name, "after FIN", repr(after_fin(name, path)), file=sys.stderr)
    report = csv.writer(sys.stdout, lineterminator="\n")
    report.writerow(["trial", "proxy", "origin", "client", "finish", "expected", "received"])
    for origin, app in CLIENTS.items():
        with server([*app, "--server-handoff", str(BACK)], BACK):
            for trial in range(1, args.trials + 1):
                for name, binary in proxies.items():
                    for client in CLIENTS:
                        # Native Rattle reads the full input and already counts the echo.
                        modes = [True] if client == "Native Rattle" else [True, False]
                        if trial % 2 == 0:
                            modes.reverse()
                        for counted in modes:
                            n = exchange(name, binary, client, counted)
                            report.writerow([trial, name, origin, client, "count" if counted else "stdin", len(DATA), n])


if __name__ == "__main__":
    main()
