"""Measure one task revision across three groups of persistent connections."""
from contextlib import closing
from functools import partial
import os
from pathlib import Path
import re
import sys
from unittest.mock import patch

from examples.apps.check import connection, request
from ..after_drain.eof.native import capture as native
from ..budget26.factors import run
from ..budget26.factors.run import base, require, retained

ARMS = ("stock", "cached", "repeat")
LIBRARY = "af06b53401f867c9a19ae50ebbb1ca1d318bff86eccc27b9e93d3f2c385bcb62"
HOSTS = {
    ("stock", "ordinary"): "613de582d39d65a8be035741bb39c6ac298c1ad030d054ac07dbbfa4f28479eb",
    ("cached", "ordinary"): "ed3bba40d62801f4ba589abe3dc786af96b16f4fb803e36002e6b6b7b669b6b2",
    ("stock", "probe"): "a4269c40745ce24d492685ea3ee4560889c3fd661c80fd3aec045f47e39e5c06",
    ("cached", "probe"): "21a3f77af20913345c35f2682ffa5428258d5f32077c74009bf5cd5a743c818d",
}


def seed(port, payload):
    require(payload == bytes(range(256)) * 4, "wrong task text")
    with closing(connection(port)) as peer:
        _, fields, body = request(peer, "PUT", "/tasks/1", 201, payload,
                                  If_None_Match="*", Connection="close")
        require(fields.get_all("ETag") == ['"1"'] and not body, "expected first revision")


def validate(pins, probe=False, *, builds=ARMS[:2]):
    expected = {"client"}
    for arm in builds:
        expected.update((run.key(arm, probe), arm + "/Http11.dll", arm + "/Apps.dll"))
    require(pins.keys() == expected and all(re.fullmatch("[0-9a-f]{64}", h) for h in pins.values()),
            "board inputs")
    kind = "probe" if probe else "ordinary"
    for arm in builds:
        require(pins[f"{arm}/Http11.dll"] == LIBRARY and pins[f"{arm}/Apps.dll"] == HOSTS[arm, kind],
                "unexpected compiler inputs")
    require(len(set(pins.values())) == len(pins) - 1, "one library and two independent applications")


def artifacts(root, probe=False):
    pins = {"client": base.digest(root / "client")}
    kind = "probe" if probe else "ordinary"
    for arm in ARMS[:2]:
        folder = root / f"{arm}-{kind}"
        for name in ("Http11.dll", "Apps.dll"):
            pins[f"{arm}/{name}"] = base.digest(folder / name)
        app = folder / "app/Apps"
        require(app.samefile(folder / "app/Store"), "wrong launch target")
        pins[run.key(arm, probe)] = base.digest(app)
    validate(pins, probe)
    return pins


def capture(root, mode):
    require(mode in ("confirm", "probe"), "mode")
    # Keep the original three cohorts, pace, reuse barrier and drain timings.
    with (patch.object(run, "jobs", partial(native.jobs, arms=ARMS)),
          patch.object(run, "artifacts", partial(artifacts, probe=mode == "probe")),
          patch.object(base, "store", seed), patch.object(retained, "cycle", native.cycle)):
        run.capture(root, mode)


if __name__ == "__main__":
    os.umask(0o077)
    capture(Path(sys.argv[1]).resolve(), sys.argv[2])
