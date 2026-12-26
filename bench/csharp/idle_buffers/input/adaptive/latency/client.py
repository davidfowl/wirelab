"""Instrument the existing scale client's GET without changing its reply checks."""
from pathlib import Path
import subprocess

from ....build import ROOT


def client_source():
    base = (ROOT / "bench/scale/main.go").read_text()
    package = base.index("package main")
    source = base[package:base.index("func run(")]
    for original, replacement in (
        ('\t"sort"\n', ""),
        (", buffer []byte) bool {", ", buffer []byte) (bool, time.Time) {"),
        ("_, err := c.peer.Write(request)", "sent := time.Now()\n\t_, err := c.peer.Write(request)"),
        ("return keep\n", "return keep, sent\n"),
    ):
        if source.count(original) != 1:
            raise ValueError("review the scale client before adding write timestamps")
        source = source.replace(original, replacement)
    return source + Path(__file__).with_name("client.go.in").read_text()


def build_client(work: Path, source=None):
    work.mkdir(parents=True, exist_ok=True)
    path = work / "load.go"
    path.write_text(client_source() if source is None else source)
    subprocess.run(["go", "build", "-o", work / "load", path], check=True)
