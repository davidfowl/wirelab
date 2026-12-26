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


def run(fault, expected=None, weak=False, existing=False):
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        shutil.copy(HERE / "PipelineEffects.tla", work)
        cfg = (HERE / "PipelineEffects.cfg").read_text().replace('"none"', f'"{fault}"')
        if existing:
            cfg = cfg.replace("Existing = FALSE", "Existing = TRUE")
        if weak:
            cfg = cfg.replace(" ExactValue", "")
            if not existing:
                cfg = cfg.replace(" ReadAfterWrite", "")
        (work / "PipelineEffects.cfg").write_text(cfg)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={work}", "-Xmx192m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-dump", "paths", "PipelineEffects"],
            cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        out = result.stdout
        if (expected or "No error has been found") not in out or (result.returncode == 0) != (expected is None):
            raise RuntimeError(out)
        states = re.search(r"(\d+) distinct states found", out)
        print(f"{fault} {existing=} {weak=} {states[1]} states", expected or "passed")
        if fault != "race":
            return
        wrong = "old" if existing else "absent"
        if weak:
            rows = (work / "paths.dump").read_text().split("\n\n")
            out = next(row for row in rows if f'lookup = "{wrong}"' in row and "seen = 2" in row)
        else:
            actions = re.findall(r"State \d+: <(\w+)", out)
            if actions[1:] != ["Submit", "Lookup", "Store", "SendPut", "SendGet", "Receive", "Receive"]:
                raise RuntimeError(out)
            print("Counterexample", " -> ".join(actions[1:]))
            out = out.split("State ")[-1]
        wire = re.search(r"wire = <<(\d+), (\d+)>>", out)
        if not wire or f'lookup = "{wrong}"' not in out:
            raise RuntimeError(out)
        statuses = tuple(map(int, wire.groups()))
        if statuses != ((204, 200) if existing else (201, 404)):
            raise RuntimeError(out)
        return statuses, wrong


def replay(trace, existing=False):
    sys.path.insert(0, str(ROOT))
    from comparison.boundary.run import PORTS, TIMEOUT, PAYLOAD, REPLACEMENT, receive, request, server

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
    gate = "if (!created) await gate;" if existing else "await gate;"
    scheduled = edit(scheduled, "response.writeHead(created", gate + " response.writeHead(created")
    scheduled = edit(scheduled, "    try {", '    if (request.method === "GET") release();\n    try {')
    late = edit(scheduled, "items.set(request.url, pending);", "items.set(request.url, await pending);")
    target = b"/single"
    statuses, wrong = trace
    previous = {"old": PAYLOAD, "absent": b""}[wrong]
    value = REPLACEMENT if existing else PAYLOAD
    head = request(b"PUT", target, b"Content-Length: 3\r\n")
    batch = (head + value +
             request(b"GET", target, b"Connection: close\r\n"))
    port = PORTS["Node"]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "scheduled.mjs"
        for handler, statuses, expected in ((late, statuses, previous), (scheduled, (204 if existing else 201, 200), value)):
            path.write_text(handler)
            with server(["node", str(path), str(port)], port):
                with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
                    if existing:
                        peer.sendall(head + PAYLOAD)
                        receive(reader, 201, b"")
                    peer.sendall(batch)
                    receive(reader, statuses[0], b"")
                    receive(reader, statuses[1], expected)
                    assert reader.read(1) == b""
            print("Node replay", statuses, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
        raise RuntimeError("Unexpected TLC jar")
    run("none")
    run("race", weak=True)
    trace = run("race", "Invariant ReadAfterWrite is violated")
    run("reverse", "Invariant WireOrder is violated")
    run("cycle", "Deadlock reached")
    run("none", existing=True)
    run("race", weak=True, existing=True)
    stale = run("race", "Invariant ExactValue is violated", existing=True)
    if args.replay:
        replay(trace)
        replay(stale, existing=True)


if __name__ == "__main__":
    main()
