"""Recreate the failed parked listener and a diagnostic on the same pinned source."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.server.admission.handover.window.watch.batch.qualification.parked.trace import build as trace

PIN = "4aec035c2a01f494cace4f152b10883e185b60a0"
WATCHER = "0eaca9e9a981e6951744f4f8e7c07dcb90c50ab6d92db63c71dc97b90d1545a4"


def prepare(dest, diagnostic):
    # Use the entire example workspace in both arms. The older diagnostic
    # normally copies just the library and example from a live checkout.
    files = subprocess.check_output(["git", "archive", PIN, "*.blood"], cwd=trace.ROOT)
    subprocess.run(["tar", "-xC", dest], input=files, check=True)
    room = dest/"src/blood/room.blood"
    expected = trace.patch(room.read_text(), wide=True)
    if sha256(expected.encode()).hexdigest() != WATCHER:
        raise ValueError("changed parked watcher")
    if diagnostic:
        # Only reuse the source edits. Do not log the intermediate source
        # path as a compiled program or reuse another checkout’s database.
        with redirect_stdout(StringIO()), patch.object(trace.probe, "prepare", return_value=None), \
             patch.object(trace.probe, "compile_example", return_value=room):
            trace.build(dest)
    else:
        room.write_text(expected)


def build(folder, name):
    binary = folder/name/"blood"
    binary.parent.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        prepare(root, name == "trace")
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", root/"db", *args], cwd=root/"examples/blood", check=True)
    print(name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for mode in ("ordinary", "trace"):
        build(Path(sys.argv[1]).resolve(), mode)
