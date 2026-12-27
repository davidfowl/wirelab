"""Short, balanced comparison on an otherwise free pair of loopback ports."""
import argparse
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
from unittest.mock import patch

from comparison.boundary.run import PORTS, TIMEOUT
from tests.interop import server
from ..copy_path import run as scale
from ..run import CASES, PATH, command, store

NAMES = ("original", "wirelab", "plain", "terminal", "repeat", "portable")
SIZES = ("3 B", "64 KiB")


def plan():
    for i in range(len(NAMES)):
        for case in SIZES[::(-1 if i % 2 else 1)]:
            for label in NAMES[i:] + NAMES[:i]:
                yield i + 1, case, label


def probe(port, data, tag):
    conn = HTTPConnection("127.0.0.1", port, timeout=TIMEOUT)
    try:
        conn.request("GET", PATH, headers={"Connection": "close", "Accept-Encoding": "identity"})
        reply = conn.getresponse()
        if reply.status != 200 or reply.read() != data:
            raise ValueError("stored bytes")
        if reply.getheader("Content-Length") != str(len(data)):
            raise ValueError("length")
        expected = '"' + sha256(data).hexdigest().upper() + '"' if tag else None
        if reply.getheader("ETag") != expected:
            raise ValueError("validator")
        return reply.getheaders()
    finally:
        conn.close()


def capture(folder, client, trial, case, label):
    size, opened, warm, count = CASES[case]
    name = "wirelab" if label in ("repeat", "portable") else label
    engine = "C#" if name == "wirelab" else "Kestrel"
    port = PORTS[engine]
    host = folder / name / ("Store.dll" if name == "wirelab" else "Origin.dll")
    config = folder / "portable.json" if label == "portable" else host.with_suffix(".runtimeconfig.json")
    settings = json.loads(config.read_text())["runtimeOptions"]["configProperties"]
    if settings["System.GC.Server"] is not True or settings.get("Http11.PortableSockets", False) != (label == "portable"):
        raise ValueError("configuration")
    paths = [host, config, client]
    if name == "wirelab":
        paths.append(host.with_name("Http11.dll"))
    hashes = {p.name: scale.digest(p) for p in paths}
    args = ["dotnet", "exec", "--runtimeconfig", str(config), str(host), str(port)]
    data = (bytes(range(256)) * (size // 256 + 1))[:size]
    with server(command(engine, args, folder, opened), port) as proc:
        store(port, data)
        headers = probe(port, data, label == "original")
        with patch.multiple(scale, SIZE=size, OPEN=opened, WARM=warm, COUNT=count):
            result = scale.run(client, port, proc.pid, False)
        if proc.poll() is not None or hashes != {p.name: scale.digest(p) for p in paths}:
            raise ValueError("host or files changed")
    return dict(trial=trial, case=case, label=label, hashes=hashes, headers=headers, warmup=warm, **result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("client", type=Path)
    parser.add_argument("--first-round", action="store_true")
    args = parser.parse_args()
    for i, case, label in plan():
        if i > 1 and args.first_round:
            break
        print(i, case, label, file=sys.stderr, flush=True)
        print(json.dumps(capture(args.folder.resolve(), args.client.resolve(), i, case, label),
                         separators=(",", ":")), flush=True)
