"""Send our tests for published CVEs to nginx, Kestrel, Go and Node on loopback.

The bytes are the ones tests/library/cve_public.py sends to our three servers.
No other input is made here. Usage, with the adapters of comparison/kit:

    python -m comparison.cve.run --nginx NGINX --kestrel Adapter.dll --go ADAPTER > new.csv
"""
import argparse
from collections import Counter
import csv
from pathlib import Path
import socket
import sys
import tempfile

from tests.interop import server
from tests.library.cve_public import CASES, EOF, NEXT, QUIET, QUIET_SECONDS

KIT = Path(__file__).resolve().parents[1] / "kit"
HELLO = "Hello World!"
KINDS = ("same", "accepted", "refused", "closed", "waits", "other")


def talk(port, steps):
    got, ending = b"", "closed"
    with socket.create_connection(("127.0.0.1", port), 5) as peer:
        for step in steps:
            try:
                if step == QUIET:
                    peer.settimeout(QUIET_SECONDS)
                    got += peer.recv(65536)
                elif step == EOF:
                    peer.shutdown(socket.SHUT_WR)
                else:
                    peer.sendall(step)
            except OSError:
                pass  # Nothing yet, or the server has closed. The last read tells which.
        peer.settimeout(4)
        try:
            while data := peer.recv(65536):
                got += data
        except ConnectionResetError:
            ending = "reset"
        except socket.timeout:
            ending = "open"
    return got, ending


def replies(data):
    """Each reply's status and body."""
    out = []
    while data:
        head, end, data = data.partition(b"\r\n\r\n")
        assert head.startswith(b"HTTP/1.1 ") and end, head[:60]
        lines = [line.split(b":", 1) for line in head.split(b"\r\n")[1:]]
        fields = {name.lower(): value.strip() for name, value in lines}
        if fields.get(b"transfer-encoding") == b"chunked":
            body, size = b"", None
            while size != 0:
                line, _, data = data.partition(b"\r\n")
                size = int(line, 16)
                body, data = body + data[:size], data[size + 2:]
        else:
            size = int(fields.get(b"content-length", len(data)))
            body, data = data[:size], data[size:]
        out.append((int(head.split()[1]), body.decode("latin1")))
    return out


def kind(expected, got, ending):
    """The text of a 404 page belongs to the test program, so only a 200 compares its body."""
    if not got:
        return "waits" if ending == "open" else "closed"
    if len(got) == len(expected) and all(
            status == want and (want != 200 or body is None or text == body.decode())
            for (status, text), (want, body) in zip(got, expected)):
        return "same"
    if len(got) == 1 and got[0][0] >= 400:
        return "refused"
    if len(got) == 2 and got[0][0] < 500 and got[1] == (200, HELLO):
        return "accepted"
    return "other"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("nginx", "kestrel", "go"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["server", "record", "case", "expected", "got", "ending", "kind"])
    with tempfile.TemporaryDirectory() as work:
        servers = {
            "nginx": ["sh", str(KIT / "nginx/adapter.sh"), args.nginx, work, "18201"],
            "Kestrel": ["dotnet", args.kestrel, "18202"],
            "Go": [args.go, "18203"],
            "Node": ["node", str(KIT / "node/adapter.mjs"), "18204"],
        }
        for name, command in servers.items():
            port, seen = int(command[-1]), Counter()
            with server(command, port):
                for record, what, request, expected in CASES:
                    steps = [request + NEXT] if isinstance(request, bytes) else request
                    data, ending = talk(port, steps)
                    got = replies(data)
                    seen[kind(expected, got, ending)] += 1
                    out.writerow([name, record, what, " ".join(str(status) for status, _ in expected),
                                  " ".join(str(status) for status, _ in got), ending, kind(expected, got, ending)])
                data, _ = talk(port, [NEXT])
                assert replies(data) == [(200, HELLO)], f"{name} no longer answers"
            print(name, *(f"{key} {seen[key]}" for key in KINDS), file=sys.stderr)


if __name__ == "__main__":
    main()
