"""Exercise the three CONNECT clients through nginx to each example server."""
import argparse
from contextlib import nullcontext
import csv
from http.client import parse_headers
from io import BytesIO
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from conformance.tunnel import batch, request
from tests.interop import server
from tests.library.consumers import DATA, EXAMPLES, HELLO, response
from tests.library.handoff import CLIENTS, RATTLE

FRONT = 18245
BACK = 18246


def observe_headers(destination):
    # Inspect the actual wire. The nginx connection variable evaluated at
    # log time can disagree with the Connection field on earlier replies.
    with socket.create_connection(("127.0.0.1", FRONT), timeout=5) as peer, peer.makefile("rb") as reader:
        peer.sendall(batch(FRONT))
        for status, option in ((204, "keep-alive"), (204, "keep-alive"), (200, "close")):
            if status == 200:
                peer.sendall(request(destination))
            line = reader.readline()
            fields = parse_headers(reader)
            if (not line.startswith(f"HTTP/1.1 {status} ".encode()) or fields.get_all("Connection") != [option]):
                raise ValueError((line, fields))
            if "Transfer-Encoding" in fields or "Content-Length" in fields:
                raise ValueError(fields)


def exchange(client, destination, compat, status):
    # Only the inner application speaks HTTP again, over the acquired stream.
    host = b" HTTP/1.1\r\nHost: " + destination.encode() + b"\r\n"
    data = (b"HEAD /" + host + b"\r\nPOST /echo" + host +
            b"Transfer-Encoding: chunked\r\n\r\n" + f"{len(DATA):x}\r\n".encode() +
            DATA + b"\r\n0\r\n\r\nGET /" + host + b"Connection: close\r\n\r\n")
    flag = "--tunnel-compat" if compat else "--tunnel"
    result = subprocess.run([*client, flag, str(FRONT), destination],
                            input=data, capture_output=True, timeout=15, check=True)
    if status != 200 or not compat:
        if result.stdout != b"refused\n":
            raise ValueError(result.stdout[:160])
        return "refused"
    reader = BytesIO(result.stdout)
    if reader.readline() != b"switched 200\n":
        raise ValueError(result.stdout[:160])
    response(reader, 200, HELLO, head=True)
    response(reader, 200, DATA)
    response(reader, 200, HELLO)
    if reader.read():
        raise ValueError("extra bytes after final GET")
    return "HEAD+echo+GET"


def compare(nginx, origin, backend):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "logs").mkdir()
        config = Path(__file__).with_name("nginx.conf").read_text()
        (root / "nginx.conf").write_text(config.replace("FRONT", str(FRONT)).replace("BACK", str(backend)))
        serving = server([*EXAMPLES[origin][0], str(backend)], backend) if origin else nullcontext()
        rows = []
        with serving, server([str(nginx), "-p", directory + "/", "-c", "nginx.conf"], FRONT):
            if origin:
                destination = f"127.0.0.1:{backend}"
                observe_headers(destination)
                rows.append(("wire", origin, "observe", 200, "keep-alive+keep-alive+close", destination))
            for name, client in CLIENTS.items():
                trials = [(502, True)] if not origin else [(200, False), (200, True), (403, True)]
                for status, compat in trials:
                    destination = f"127.0.0.1:{backend if status != 403 else backend + 1}"
                    outcome = exchange(client, destination, compat, status)
                    rows.append((name, origin or "offline", "compat" if compat else "strict",
                                 status, outcome, destination))
        trace = (root / "trace").read_text().splitlines()
        if len(trace) != 3 * len(rows):
            raise ValueError(trace)
        for index, (*row, destination) in enumerate(rows):
            group = trace[3 * index:3 * index + 3]
            connection = group[0].split()[0]
            status = row[3]
            upstream = "-" if status == 403 else destination
            if group != [f"{connection} HEAD localhost:{FRONT} 204 -",
                         f"{connection} GET localhost:{FRONT} 204 -",
                         f"{connection} CONNECT {destination} {status} {upstream}"]:
                raise ValueError(group)
            yield row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", required=True, type=Path)
    nginx = parser.parse_args().nginx.resolve()
    if not __debug__:
        raise RuntimeError("response checks require assertions")
    for exe in (RATTLE, Path(EXAMPLES["rattle"][0][0])):
        if exe.read_bytes() != exe.with_suffix(".verdict").read_bytes():
            raise ValueError(f"{exe} differs from the Rattle verdict")
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(("client", "origin", "policy", "nginx_status", "result"))
    for origin in EXAMPLES:
        output.writerows(compare(nginx, origin, BACK))
    # Reserve a local port without listening. No outside service receives traffic.
    with socket.socket() as offline:
        offline.bind(("127.0.0.1", 0))
        output.writerows(compare(nginx, None, offline.getsockname()[1]))


if __name__ == "__main__":
    main()
