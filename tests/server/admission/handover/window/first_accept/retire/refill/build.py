"""Combine the guarded cadence with the last-handover extension in a disposable watcher."""
from hashlib import sha256
from pathlib import Path
import sys

from tests.server.admission.handover.window import preimage
from ....watch.batch.qualification.parked.cadence.build import candidate, patch, pins, probe, ROOT
from ....watch.boundary import function
from ..build import extend


def combined(source):
    expected = pins(source)
    guarded = candidate(patch(source, wide=True))
    if (sha256(source.encode()).hexdigest(), sha256(guarded.encode()).hexdigest()) != (expected.source, expected.guarded):
        raise ValueError("changed watcher")
    original = function(guarded, "protected_wait")
    wait = function(extend(source, False), "protected_wait")
    guarded = probe.change(guarded, original, wait)
    return probe.change(guarded, "protected_wait(since, moved, now)", "protected_wait(since, moved, now, 2)")


def build(dest):
    preimage.prepare(dest)
    path = dest / "src/blood/room.blood"
    path.write_text(combined(path.read_text()))
    print("watcher", sha256(path.read_bytes()).hexdigest(), flush=True)
    binary = probe.compile_example(dest)
    print("binary", sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
