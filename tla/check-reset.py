"""Check when a client may publish a 205 and replay every premature EOF in the model."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
JAR = Path(os.getenv("TLC_JAR", ROOT.parent / "scratch/tla2tools.jar")).resolve()


def state(text):
    return dict(re.findall(r'/\\ (\w+) = "?([a-zA-Z0-9]+)', text))


def check(fault, expected=None, weak=False):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(HERE / "ResetPipeline.tla", work)
        cfg = (HERE / "ResetPipeline.cfg").read_text().replace('"none"', f'"{fault}"')
        if weak:
            cfg = cfg.replace(" CompleteBeforePublish", "")
        (work / "ResetPipeline.cfg").write_text(cfg)
        proc = subprocess.run(
            ["java", f"-Djava.io.tmpdir={work}", "-Xmx128m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-dump", "paths", "ResetPipeline"],
            cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        log = proc.stdout
        if (expected or "No error has been found") not in log or (proc.returncode == 0) != (expected is None):
            raise RuntimeError(log)
        count = re.search(r"(\d+) distinct states found", log)[1]
        print(f"{fault} {weak=} {count} states", expected or "passed")
        if expected:
            actions = re.findall(r"State \d+: <(\w+)", log)[1:]
            print(" -> ".join(actions))
            last = state(log.split("State ")[-1])
            if fault != "stall":
                if last["published"] != "TRUE" or last["width"] != "5" or actions[-1] != "Publish":
                    raise RuntimeError(log)
                return int(last["read"])
            return
        rows = [state(text) for text in (work / "paths.dump").read_text().strip().split("\n\n")]
        if weak:
            if not any(r["published"] == "TRUE" and r["done"] == "rejected" for r in rows):
                raise RuntimeError("Weak run never published an interrupted response")
            return
        cuts = {int(r["sent"]) for r in rows if r["done"] == "rejected"}
        widths = {int(r["width"]) for r in rows if r["done"] == "success"}
        if cuts != set(range(5)) or widths != {0, 5}:
            raise RuntimeError((cuts, widths))
        return cuts


def replay(cuts):
    sys.path.insert(0, str(ROOT))
    from comparison.boundary.run import HERE as fixtures, PORTS, TIMEOUT, check_lengths, server
    from comparison.boundary.replay import replay_cuts

    port = PORTS["Node"]
    with server(["node", str(fixtures / "origin.mjs"), str(port)], port):
        captures = check_lengths("Node", port)
    [capture] = [row for row in captures if len(row[1]) == 10 and row[3] == "chunked"]
    replay_cuts(capture, sorted(cuts), TIMEOUT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O for client assertions")
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
        raise RuntimeError("Unexpected TLC jar")
    cuts = check("none")
    check("lastChunk", weak=True)
    for fault, position in (("skip", 0), ("lastChunk", 3)):
        offset = check(fault, "Invariant CompleteBeforePublish is violated")
        if offset != position or offset not in cuts:
            raise RuntimeError((fault, offset))
    check("stall", "Deadlock reached")
    if args.replay:
        replay(cuts)


if __name__ == "__main__":
    main()
