"""Disposable build for the two callback entry points exercised by DispatchProbe."""
from pathlib import Path
import shutil
import sys

from ...idle_buffers.build import build_probe
from ...idle_buffers.capacity.build import HERE

HANDLER = "var operation = buffered.Handler(request!, token);"
PRODUCER = "deadline.Check();\n            var token = deadline.Token;\n            upload = input;"


def build(work):
    # Keep both deadline budgets running. Recheck after queueing. This
    # covers entry only. A later socket await can change threads again.
    tree = work / "plain/handoff"
    build_probe(tree, [HERE / "Program.cs.in", HERE / "Boundary.cs.in"], [
        ("Application.cs", HANDLER,
         "await Task.Yield();\n                token.ThrowIfCancellationRequested();\n                " + HANDLER),
        ("HttpResponseBody.cs", PRODUCER, "await Task.Yield();\n            " + PRODUCER),
    ])
    # Run the same compiled checks beside the measured library.
    for name in ("Checks.dll", "Checks.deps.json", "Checks.runtimeconfig.json"):
        shutil.copy(work / "publish" / name, tree / "publish")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
