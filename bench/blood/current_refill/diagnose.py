"""Rebuild the reviewer's disposable A/R/S observations on the pinned listener."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.server.admission.handover.window.watch.batch.qualification.parked.trace import build, capture
from tests.server.admission.handover.window.watch.observe import with_output
from .build import prepare, seat

ORDER = ("stock", "refill", "refill", "stock")
CASES = [(arm, "return") for arm in ORDER] + [("bounded", case) for case in ("return", "planned", "paused")]


def instrument(out, arm):
    def source(dest, *, revision):
        if revision != build.preimage.PARKED:
            raise ValueError("unexpected diagnostic input")
        dest.mkdir()
        prepare(dest, arm)

    def adapt(room, wide):
        if arm == "stock":
            return seat.change(room, "    let quiet = patience(listener.moved.load(.SeqCst), now)",
                               "    let moved = listener.moved.load(.SeqCst)\n    let quiet = patience(moved, now)")
        return room

    def output(room, names):
        return with_output(room, [n for n in names if arm != "stock" or n != "accept_some"])

    def compile_example(dest):
        db = dest/"db"
        db.mkdir()
        target = out/(arm+"_trace")
        subprocess.run(["blood", "--db", db, "build", "-o", target], cwd=dest/"examples/blood", check=True)
        return target

    def qualify(text, old, new):
        # Only instrument accepts. Leave stray connections untouched.
        if old == "        let watched = try watch(":
            suffix = "mut state.poll, peer, place)"
            old, new = old+suffix, new+suffix
        if old == "else { sit(mut table, move guest) }":
            start = text.index("priv fn accept_clients(")
            return text[:start] + seat.change(text[start:], old, new)
        return seat.change(text, old, new)

    with TemporaryDirectory() as tmp, patch.object(build.probe, "change", qualify), \
         patch.object(build.preimage, "prepare", source), patch.object(build, "patch", adapt), \
         patch.object(build, "with_output", output), patch.object(build.probe, "compile_example", compile_example):
        build.build(Path(tmp)/arm)


if __name__ == "__main__":
    _, folder, action = sys.argv
    out = Path(folder).resolve()
    if action == "build":
        out.mkdir(parents=True, exist_ok=True)
        for arm in ("stock", "refill", "bounded"):
            instrument(out, arm)
    elif action == "record":
        for arm, case in CASES:
            row = capture.sample(out/(arm+"_trace"), case)
            print(json.dumps(dict(arm=arm, **row)), flush=True)
    else:
        raise ValueError(action)
