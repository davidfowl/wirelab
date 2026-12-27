"""Check cold and warm leases on an isolated copy of the direct reader."""
from pathlib import Path
import sys
from unittest.mock import patch

from bench.csharp.idle_buffers.build import build_probe
from .. import audit


def build(work):
    direct = work / "sources/direct"
    # The first request still calls the normal readiness probe. For subsequent
    # requests count parks after the receive owner returned its storage.
    start = "else owner?.ReleaseBuffers();"
    edits = [("SocketWatch.cs", start, start + "\n            if (owner != null) Leases.Park();")]
    for name in ("ordinary", "stale", "omit"):
        changes = edits.copy()
        if name == "stale":
            # The client is waiting for the idle sample before sending more.
            # Make the first attempt find an empty socket on each warm read.
            changes.append(("SocketWatch.cs", "idle = owner;", "idle = owner; if (owner != null) more = true;"))

        def instrument(tree, templates, trace):
            build_probe(tree, templates, trace + changes, root=direct)

        with patch.object(audit, "ROOT", direct), patch.object(audit, "build_probe", instrument):
            audit.build(work / name, name == "omit")


def check(work):
    for name in ("ordinary", "stale", "omit"):
        try:
            audit.audit(work / name, False)
        except ValueError as error:
            if name != "omit" or str(error) != "clear request omitted":
                raise
            print("missing clear rejected")
        else:
            if name == "omit":
                raise RuntimeError("missing clear escaped")
            print(name, "lease counts passed")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("reply checks require assertions")
    (build if sys.argv[1] == "--build" else check)(Path(sys.argv[2]).resolve())
