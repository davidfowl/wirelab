"""Inject a failed replacement rent after a real split GET on a scripted transport."""
from pathlib import Path
import subprocess
import sys

from ...build import build_probe
from ..build import CLEANUP, READ, WAIT

HERE = Path(__file__).resolve().parent


def build(tree, corrected):
    pool = "ArrayPool<byte>.Shared"
    anchor = "// One instance owns the unread bytes"
    wait = WAIT.replace("transport is NetworkStream", "transport is Peer")
    wait = wait.replace(pool + ".Rent(Http11.Limits.ReadBufferBytes)", "Peer.Replace()")
    # Count clear requests at return sites. Keep the pool itself unchanged.
    give = pool + ".Return"
    _, original, fixed = CLEANUP
    cleanup = fixed if corrected else original
    storage = "if (storage != null) " + give
    edits = [
        ("Wire.cs", anchor, (HERE / "Peer.cs.in").read_text() + "\n" + anchor),
        ("Wire.cs", READ, wait.replace(give, "Peer.Return")),
        ("Wire.cs", original, cleanup.replace(give, "Peer.Return")),
        ("ResponseBuffer.cs", storage, storage.replace(give, "Peer.Return")),
    ]
    build_probe(tree, [HERE / "Program.cs.in"], edits)


def check(work):
    for name in ("original", "corrected"):
        tree = work / name
        build(tree, name == "corrected")
        for fail in (False, True):
            command = ["dotnet", tree / "publish/Probe.dll", str(fail)]
            output = subprocess.check_output(command, timeout=15, text=True)
            counts = tuple(map(int, output.split()))
            expected = (1, 1, 1) if fail else (2, 1, 1)
            if name == "original" and fail:
                expected = (1, 0, 0)  # Empty input skipped both other returns.
            if counts != expected:
                raise ValueError(f"{name} failed rent={fail}, expected {expected}, got {counts}")
            print(name, "failed rent" if fail else "EOF", "input, split line, response", counts)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
