"""Run the idle lease audit and its no-clear control on the inlined Session."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bench.deployment.heap.sustained import audit
from .edit import inline


def check(work):
    build = audit.build_probe
    source = audit.ROOT / "src/csharp"

    def instrument(tree, templates, changes):
        # Copy the traced Fill body, including the park marker at release.
        wire = (source / "Wire.cs").read_text()
        for name, old, new in changes:
            if name == "Wire.cs":
                wire = wire.replace(old, new)
        original = (source / "Server.cs").read_text()
        candidate = inline(wire, original)
        if candidate.count("ReleaseBuffers(); Leases.Park();") != 1:
            raise ValueError("missing inlined park observation")
        build(tree, templates, [*changes, ("Server.cs", original, candidate)])

    with patch.object(audit, "build_probe", instrument):
        audit.check(work)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("reply checks require assertions")
    with TemporaryDirectory(dir=sys.argv[1] if len(sys.argv) > 1 else None) as folder:
        check(Path(folder))
