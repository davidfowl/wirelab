"""Challenge the compiled comparison using the five decoded methods."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from . import bridge


def controls(parts):
    bridge.check(*parts)
    _, idle, _, core, wrapper = range(5)
    tests = [
        ("first wait uses required mode", idle, 31, "name", "ldc.i4.0"),
        ("skip positive data", idle, 36, "targets", [parts[idle].rows[-1]["start"]]),
        ("return enters retry", idle, 37, "targets", [parts[idle].rows[46]["start"]]),
        ("retry opts in", wrapper, 1, "name", "ldc.i4.1"),
        ("skip active check", core, 188, "targets", [parts[core].rows[192]["start"]]),
        ("swapped active guard", core, 191, "name", "brfalse.s"),
        ("bypass buffered suffix", core, 4, "name", "blt.s"),
        ("lost resume", core, 177, "symbol", "IdleSlots+Slot::Void Release()"),
    ]
    for label, method, index, key, bad in tests:
        altered = list(parts)
        altered[method] = deepcopy(parts[method])
        row = altered[method].rows[index]
        if row[key] == bad:
            raise ValueError(f"unchanged control: {label}")
        row[key] = bad
        try:
            bridge.check(*altered)
        except ValueError:
            print("caught", label)
        else:
            raise ValueError(f"accepted: {label}")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        controls(bridge.methods(Path(sys.argv[1]).resolve(), bridge.inspector(Path(tmp))))
