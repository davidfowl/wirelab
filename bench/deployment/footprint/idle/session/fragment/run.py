"""Reapply the controlled split-Host workload with an identical stock repeat."""
from hashlib import sha256
from pathlib import Path
import re
from shutil import copytree
import sys
from unittest.mock import patch

from ....first_fill.writer.reconnect.frames.fragment import run as probe
from ..edit import PIN, edit

ARMS = ("stock", "step", "repeat")
FILES = [f"{arm}/{dll}.dll" for arm in ARMS for dll in ("Http11", "AllocationProbe")]


def manifest(root):
    return "".join(f"{sha256((root / name).read_bytes()).hexdigest()}  {name}\n" for name in FILES)


def check(root, live=False):
    text = (root / "builds.sha256").read_text()
    hashes = {}
    for name, line in zip(FILES, text.splitlines(), strict=True):
        digest, path = line.split("  ")
        if name != path or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(line)
        hashes[name] = digest
    for name in FILES[:2]:
        if hashes[name] != hashes[name.replace("stock", "repeat")]:
            raise ValueError(f"repeat differs from {name}")
    if hashes["stock/Http11.dll"] == hashes["step/Http11.dll"]:
        raise ValueError("missing candidate")
    if live and manifest(root) != text:
        raise ValueError("DLLs changed")


def run(command, root):
    if command == "build":
        with patch.multiple(probe, ARMS=ARMS[:2], PIN=PIN, edit=edit):
            probe.build(root)
        copytree(root / "stock", root / "repeat")
        (root / "builds.sha256").write_text(manifest(root))
        check(root, live=True)
    elif command == "capture":
        check(root, live=True)
        with patch.object(probe, "ARMS", ARMS):
            probe.capture(root)
        check(root, live=True)
    elif command == "report":
        check(root)
        with patch.object(probe, "ARMS", ARMS):
            probe.report(root / "trials.csv")
    else:
        raise ValueError(command)


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]).resolve())
