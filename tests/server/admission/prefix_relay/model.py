"""Check both relay policies and extract one terminating trace for each."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from .run import validate

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[4] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def project(actions, mode):
    # A model transition may occur before the peer observes it. Keep only
    # the externally visible partial order shared by the driver and model.
    names = dict(Prefix="downstream", First="upstream", DeliverFirst="first",
                 Queue="queued", ObserveEOF="retired", ObserveWaiter="admitted",
                 Suffix="suffix", Second="fresh" if mode == "hold" else "same",
                 DeliverSecond="second")
    expected = [names[action] for action in actions if action in names]
    for language in ("csharp", "blood", "rattle"):
        path = HERE / (language + ".json")
        if language == "rattle" and not path.exists():
            print("Native Rattle trace unavailable")
            continue
        artifact = json.loads(path.read_text())
        row, = (record for record in artifact["runs"] if record["mode"] == mode)
        validate(row, language)
        observed = [event for event, _, _ in row["events"] if event in names.values()]
        if observed != expected:
            raise ValueError((language, observed, expected))
        print(language, " -> ".join(observed))


def check(fault="none", mode=None, violation=None, *, weakened=False):
    modes = '{"hold","forward"}' if mode is None else '{"' + mode + '"}'
    extra = violation if violation in ("DownstreamProtected", "Witness") else ""
    config = f"""SPECIFICATION Spec
CONSTANTS Modes = {modes} Fault = "{fault}"
INVARIANTS ForwardedProtected {"" if weakened else "NoReplay"} Order {extra}
PROPERTY Progress
"""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "PrefixRelay.tla", folder)
        Path(folder, "PrefixRelay.cfg").write_text(config)
        result = subprocess.run(
            ["java", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "PrefixRelay"], cwd=folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    verdict = f"Invariant {violation} is violated" if violation else "No error has been found"
    if verdict not in output or bool(result.returncode) != bool(violation):
        raise ValueError(output[-3000:])
    counts = [line for line in output.splitlines() if "distinct states found" in line][-1]
    print(f"{fault} {mode or 'both'} weakened={weakened}: {verdict}. {counts}")
    if violation:
        actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
        last = output.rsplit("State ", 1)[-1]
        fields = dict(re.findall(r'^/\\ (\w+) = (.+)$', last, re.M))
        order = ('<<"first", "waiter", "fresh">>' if mode == "hold"
                 else '<<"first", "same", "waiter">>')
        valid = {
            "DownstreamProtected": fields["relay"] == '"heldG"' and fields["retired"] == "TRUE",
            "ForwardedProtected": fields["relay"] == '"forwardedG"' and fields["retired"] == "TRUE",
            "NoReplay": (fields["sends"] == '<<"same", "same">>' if fault == "duplicate"
                         else fields["eof"] == "TRUE" and fields["sends"] == '<<"stale">>'),
            "Witness": (fields["requests"] == fields["replies"] == order
                        and fields["delivered"] == "<<1, 2>>" and fields["waiter"] == '"observed"'),
        }
        if not valid[violation]:
            raise ValueError(last)
        if violation == "Witness":
            project(actions, mode)
        print(" -> ".join(actions), "second upstream sends", fields["sends"])


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check()
    check(mode="hold", violation="DownstreamProtected")
    check("active", "forward", "ForwardedProtected")
    check("stale", "hold", "NoReplay")
    check("duplicate", "forward", weakened=True)
    check("duplicate", "forward", "NoReplay")
    for mode in ("hold", "forward"):
        check(mode=mode, violation="Witness")
