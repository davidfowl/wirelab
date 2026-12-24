"""One Linux loopback client process per trial. Exclude launch and connection setup."""
import argparse
import csv
import socket
import subprocess
import sys

from bench.library import memory, process_clock
from bench.sources import record_adapters
from conformance.source import receive
from tests.library.handoff import CLIENTS

PAYLOAD = bytes(range(64))
REPLIES = b"HTTP/1.1 204 No Content\r\n\r\n" * 2


def measure(command, kind):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(10)
        port = listener.getsockname()[1]
        authority = f"localhost:{port}".encode()
        head = b" HTTP/1.1\r\nHost: " + authority + b"\r\n"
        batch = b"HEAD /1" + head + b"\r\nGET /2" + head + b"\r\n"
        if kind == "connect":
            request = b"CONNECT " + authority + head + b"\r\n"
            reply = b"HTTP/1.1 200 OK\r\n\r\n"
        else:
            fields = b"Connection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n"
            request = b"GET /handoff" + head + fields
            reply = b"HTTP/1.1 101 Switching Protocols\r\n" + fields

        with subprocess.Popen([*command, "--handoff", "batch-" + kind, str(port)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                proc.stdin.write(PAYLOAD)
                proc.stdin.close()
                with listener.accept()[0] as peer:
                    peer.settimeout(10)
                    receive(peer, batch)
                    clock = process_clock(proc.pid)
                    before = memory(proc.pid, "smaps_rollup", "Rss")
                    start = clock()
                    peer.sendall(REPLIES)
                    receive(peer, request)
                    sent = clock()
                    peer.sendall(reply + PAYLOAD)
                    receive(peer, PAYLOAD)
                    if peer.recv(1):
                        raise ValueError("unexpected extra application bytes")
                    finish = clock()
                    after = memory(proc.pid, "smaps_rollup", "Rss")
                    peak = memory(proc.pid, "status", "VmHWM")
                    peer.shutdown(socket.SHUT_WR)
                if proc.wait(timeout=10) or proc.stdout.read() != PAYLOAD:
                    raise ValueError("client lost or changed the protocol bytes")
                return sent - start, finish - sent, finish - start, before, after, peak
            finally:
                if proc.poll() is None:
                    proc.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=7)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("expected positive trial count")
    record_adapters()
    report = csv.writer(sys.stdout, lineterminator="\n")
    report.writerow(["operation", "trial", "client", "request_ns", "transfer_ns", "cpu_ns",
                     "before_kib", "after_kib", "hwm_kib"])
    clients = list(CLIENTS.items())
    for trial in range(1, args.trials + 1):
        for kind in (("connect", "upgrade") if trial % 2 else ("upgrade", "connect")):
            clients = clients[1:] + clients[:1]
            for name, command in clients:
                report.writerow([kind, trial, name, *measure(command, kind)])


if __name__ == "__main__":
    main()
