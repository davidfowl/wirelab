"""Compare the same scripted .NET listener with different launch continuations."""
import argparse
from contextlib import nullcontext
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.server.simulation import listener
from .. import variant

CAPTURED = "await Task.CompletedTask.ConfigureAwait(" \
    "ConfigureAwaitOptions.ForceYielding | ConfigureAwaitOptions.ContinueOnCapturedContext);"
ARMS = ("stored", "captured", "detached")


def prepare(work, arm):
    shutil.copy(listener.ROOT / "Directory.Build.props", work)
    app = listener.prepare(work)
    if "runtime-async=on" not in (app / "Http11.csproj").read_text():
        raise ValueError("expected runtime async")
    if arm != "stored":
        with patch.object(variant, "YIELD", CAPTURED) if arm == "captured" else nullcontext():
            variant.configure(app.parent, "first", False)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=ARMS)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        listener.run(prepare(Path(tmp), args.arm), 1000)
