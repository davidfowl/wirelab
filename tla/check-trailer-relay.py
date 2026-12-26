"""Check section identity through a relay and replay TLC's visible terminal streams."""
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
EVENTS = ("head", "body", "zero", "trailer", "cr", "lf", "next")


def terminal_states(dump, merged):
    states = set()
    streams = set()
    for text in dump.strip().split("\n\n"):
        row = dict(re.findall(r"^/\\ (\w+) = (.+)$", text, re.M))
        if row["done"] == '"pending"':
            continue
        keep = row["keep"] == "TRUE"
        sent = int(row["sent"])
        wire = tuple(re.findall(r'"(\w+)"', row["wire"]))
        assert wire == tuple(e for e in EVENTS[:sent] if keep or e != "trailer")
        assert (row["done"] == '"success"') == (sent == len(EVENTS))
        if sent == len(EVENTS) and keep:
            assert row["initial"] == ('<<"start", "end">>' if merged else '<<"start">>')
            assert row["tails"] == ('<<>>' if merged else '<<"end">>')
        states.add((keep, sent))
        streams.add(wire)
    assert states == {(keep, n) for keep in (True, False) for n in (1, 2, 3, 4, 5, 7)}
    return sorted(streams)


def check(fault, expected=None, weak=False):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(HERE / "TrailerRelay.tla", work)
        cfg = (HERE / "TrailerRelay.cfg").read_text().replace('"none"', f'"{fault}"')
        if weak:
            cfg = cfg.replace(" Separate", "")
        (work / "TrailerRelay.cfg").write_text(cfg)
        proc = subprocess.run(
            ["java", f"-Djava.io.tmpdir={work}", "-Xmx128m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-dump", "paths", "TrailerRelay"],
            cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        log = proc.stdout
        if (expected or "No error has been found") not in log or (proc.returncode == 0) != (expected is None):
            raise RuntimeError(log)
        count = re.search(r"(\d+) distinct states found", log)[1]
        print(f"{fault} {weak=} {count} states", expected or "passed")
        if expected:
            actions = re.findall(r"State \d+: <(\w+)", log)[1:]
            print(" -> ".join(actions))
            if fault != "stall":
                assert actions[-1] == "Publish"
                assert actions.count("Read") == (6 if fault == "merge" else 3)
            return
        return terminal_states((work / "paths.dump").read_text(), weak)


def replay(streams):
    sys.path.insert(0, str(ROOT))
    from tests.client.sections import ADDR, BODY, EMPTY, FIELDS, HEAD, NEXT, ZERO, exchange
    from tests.interop import port_lock
    from comparison.boundary.replay import CLIENTS
    parts = dict(head=HEAD, body=BODY, zero=ZERO, trailer=b"X-Note: end\r\n",
                 cr=b"\r", lf=b"\n", next=EMPTY)
    with port_lock(ADDR[1]), socket.create_server(ADDR) as listener:
        listener.settimeout(8)
        for name, cmd in CLIENTS.items():
            for wire in streams:
                expected = None
                if wire[-1] == "next":
                    trailer = b"x-note:end\r\n" if "trailer" in wire else b""
                    expected = FIELDS + trailer + b"\r\n200 3\nabc" + NEXT
                try:
                    exchange(listener, cmd, [parts[event] for event in wire], expected)
                except Exception as error:
                    raise RuntimeError((name, wire)) from error
            print(name, len(streams), "distinct relay streams passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O for trace assertions")
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
        raise RuntimeError("Unexpected TLC jar")
    streams = check("none")
    assert check("merge", weak=True) == streams
    check("merge", "Invariant Separate is violated")
    check("early", "Invariant BeforePublish is violated")
    check("stall", "Deadlock reached")
    if args.replay:
        replay(streams)
