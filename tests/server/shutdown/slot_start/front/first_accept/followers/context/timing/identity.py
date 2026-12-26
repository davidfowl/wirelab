"""Reject a runtime owner that differs from the driver label."""
from contextlib import redirect_stdout
from functools import partial
from io import StringIO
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
    output = StringIO()
    with (patch.object(variant, "YIELD", CAPTURED), variant.candidate(),
          patch.object(wait.registration, "counters", partial(counters, detached=True)),
          redirect_stdout(output)):
        wait.placement.capture([("first", "overlap")], True, registration=True)
    observed = list(map(json.loads, output.getvalue().splitlines()))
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
