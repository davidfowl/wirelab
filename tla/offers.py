"""Project origin exchanges from TLC's two-request trailer negotiation model."""
import hashlib
from itertools import product
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parent.parent / "scratch/tla2tools.jar")).resolve()
PAIRS = tuple(product((False, True), repeat=2))
POLICIES = ("always", "never", "offered")


def flags(text):
    return tuple(value == "TRUE" for value in re.findall(r"TRUE|FALSE", text))


def project(dump, sticky):
    cases = {}
    terminals = set()
    for block in dump.strip().split("\n\n"):
        row = dict(re.findall(r"^/\\ (\w+) = (.+)$", block, re.M))
        received = flags(row["seen"])
        if len(received) != 2:
            continue
        policy = row["policy"].strip('"')
        client, capable = flags(row["client"]), flags(row["capable"])
        offers, notes = flags(row["offers"]), flags(row["replies"])
        assert offers == tuple(c and p for c, p in zip(client, capable))
        assert received == tuple(o and n for o, n in zip(offers, notes))
        terminals.add((policy, client, capable))
        # Different client and relay choices can produce identical origin inputs.
        key = (policy, offers)
        assert cases.setdefault(key, notes) == notes
    assert terminals == set(product(POLICIES, PAIRS, PAIRS))
    assert set(cases) == set(product(POLICIES, PAIRS))
    for policy, offers in cases:
        expected = {"always": (True, True), "never": (False, False),
                    "offered": (offers[0],) * 2 if sticky else offers}
        assert cases[policy, offers] == expected[policy]
    return cases


def run(fault, expected=None, weak=False):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(HERE / "TrailerOffers.tla", work)
        cfg = (HERE / "TrailerOffers.cfg").read_text().replace('"none"', f'"{fault}"')
        if weak:
            cfg = cfg.replace(" PerRequest", "")
        (work / "TrailerOffers.cfg").write_text(cfg)
        proc = subprocess.run(
            ["java", f"-Djava.io.tmpdir={work}", "-Xmx128m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-dump", "paths", "TrailerOffers"],
            cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        log = proc.stdout
        if (expected or "No error has been found") not in log or (proc.returncode == 0) != (expected is None):
            raise RuntimeError(log)
        if expected:
            steps = re.findall(r"State \d+: <(\w+)", log)[1:]
            print(fault, expected, " -> ".join(steps))
            if fault == "sticky":
                assert steps[-1] == "Reply" and steps.count("Reply") == 2
            if fault == "copy":
                assert steps[-1] == "Request"
            if fault == "stall":
                assert steps.count("Reply") == 2 and steps.count("Receive") == 1
            return
        count = int(re.search(r"([0-9,]+) distinct states found", log)[1].replace(",", ""))
        print(fault, f"{weak=}", count, "states")
        return project((work / "paths.dump").read_text(), weak)


def offer_cases():
    if not __debug__:
        raise RuntimeError("Run without -O for trace assertions")
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
        raise RuntimeError("Unexpected TLC jar")
    cases = run("none")
    changed = run("sticky", weak=True)
    assert {k for k in cases if cases[k] != changed[k]} == {
        ("offered", (False, True)), ("offered", (True, False))}
    run("sticky", "Invariant PerRequest is violated")
    run("copy", "Invariant Promised is violated")
    run("stall", "Deadlock reached")
    return cases


if __name__ == "__main__":
    print(len(offer_cases()), "distinct origin projections")
