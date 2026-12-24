"""Check independent pipeline obligations and replay a stale result on loopback."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
JAR = Path(os.getenv("TLC_JAR", ROOT.parent / "scratch/tla2tools.jar")).resolve()


def run(fault, expected=None, weak=False):
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        shutil.copy(HERE / "PipelineEffects.tla", work)
        cfg = (HERE / "PipelineEffects.cfg").read_text().replace('"none"', f'"{fault}"')
        if weak:
            cfg = cfg.replace(" ReadAfterWrite", "")
        (work / "PipelineEffects.cfg").write_text(cfg)
        result = subprocess.run(
            ["java", "-Xmx192m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-dump", "paths", "PipelineEffects"],
            cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        out = result.stdout
        if (expected or "No error has been found") not in out or (result.returncode == 0) != (expected is None):
            raise RuntimeError(out)
        states = re.search(r"(\d+) distinct states found", out)
        print(f"{fault} {weak=} {states[1]} states", expected or "passed")
        if fault != "race":
            return
        if weak:
            out = (work / "paths.dump").read_text()
        else:
            actions = re.findall(r"State \d+: <(\w+)", out)
            if actions[1:] != ["Submit", "Lookup", "Store", "SendPut", "SendGet", "Receive", "Receive"]:
                raise RuntimeError(out)
            print("Counterexample", " -> ".join(actions[1:]))
            out = out.split("State ")[-1]
        stale = re.search(r"wire = <<(\d+), (404)>>", out)
        if not stale or stale[1] != "201":
            raise RuntimeError(out)
        return tuple(map(int, stale.groups()))


def replay(trace):
    sys.path.insert(0, str(ROOT))
    from comparison.boundary.run import PORTS, TIMEOUT, PAYLOAD, receive, request, server

    if not __debug__:
        raise RuntimeError("Run without -O for response checks")
    source = (ROOT / "comparison/boundary/origin.mjs").read_text()
    # Hold the PUT after reading its body until the GET enters. No sleeps
    # or dependence on whether TCP coalesces the two requests.
    def edit(text, old, new):
        if text.count(old) != 1:
            raise ValueError(old)
        return text.replace(old, new)

    scheduled = "let release;\nconst gate = new Promise(resolve => { release = resolve; });\n" + source
    scheduled = edit(scheduled, "response.writeHead(201);", "await gate; response.writeHead(201);")
    scheduled = edit(scheduled, "    try {", '    if (request.method === "GET") release();\n    try {')
    late = edit(scheduled, "items.set(request.url, pending);", "items.set(request.url, await pending);")
    target = b"/single"
    batch = (request(b"PUT", target, b"Content-Length: 3\r\n") + PAYLOAD +
             request(b"GET", target, b"Connection: close\r\n"))
    port = PORTS["Node"]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "scheduled.mjs"
        for handler, statuses, expected in ((late, trace, b""), (scheduled, (201, 200), PAYLOAD)):
            path.write_text(handler)
            with server(["node", str(path), str(port)], port):
                with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
                    peer.sendall(batch)
                    receive(reader, statuses[0], b"")
                    receive(reader, statuses[1], expected)
                    assert reader.read(1) == b""
            print("Node replay", statuses, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != "b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7":
        raise RuntimeError("Unexpected TLC jar")
    run("none")
    run("race", weak=True)
    trace = run("race", "Invariant ReadAfterWrite is violated")
    run("reverse", "Invariant WireOrder is violated")
    run("cycle", "Deadlock reached")
    if args.replay:
        replay(trace)


if __name__ == "__main__":
    main()
