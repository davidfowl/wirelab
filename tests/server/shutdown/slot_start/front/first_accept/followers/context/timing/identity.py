"""Reject a runtime owner that differs from the driver label."""
from functools import partial
import json
from unittest.mock import patch

from .capture import CAPTURED, counters, variant, wait


def verify(row, labelled=False):
    split = row["arm"] == "first"
    if row["arm"] not in ("async", "first") or row["launch"] != ("captured" if split else "stored"):
        raise ValueError("wrong driver")
    if labelled:
        if "ownerOptions" in row:
            raise ValueError("unexpected library witness")
    elif type(row.get("ownerOptions")) is not int or row["ownerOptions"] != (5 if split else 0):
        raise ValueError("unexpected library options")


def control():
    # Compile the detached owner with the same captured label. Require
    # the actual loopback measurements to catch it through the getter.
    original = wait.placement.measure
    observed = []

    def measure(binary, *args):
        with patch("builtins.print", side_effect=retain):
            original(binary, *args)

    def retain(line, **kwargs):
        observed.append(json.loads(line))

    with (patch.object(variant, "YIELD", CAPTURED), variant.candidate(),
          patch.object(wait.registration, "counters", partial(counters, detached=True)),
          patch.object(wait.placement, "measure", measure)):
        wait.placement.capture([("first", "overlap")], True, registration=True)
    if [row["queued"] for row in observed] != [1, 128]:
        raise ValueError("missing control")
    for row in observed:
        verify(dict(row, ownerOptions=5))
        if row["ownerOptions"] != 4:
            raise ValueError("expected detached owner")
        try:
            verify(row)
        except ValueError as error:
            if str(error) != "unexpected library options":
                raise
            print(row["queued"], row["launch"], row["ownerOptions"], error)
        else:
            raise ValueError("detached substitution passed")


if __name__ == "__main__":
    control()
