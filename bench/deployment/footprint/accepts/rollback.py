"""Run the existing #233 live, cancellation and held-join schedules."""
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

from tests.server.shutdown.slot_start import run, variant
from .limit import limit


def check():
    apply = variant.apply

    def instrument(path, gate, injected):
        apply(path, gate, injected)
        limit(path)

    with tempfile.TemporaryDirectory() as tmp, patch.object(variant, "apply", instrument):
        for name in ("Live", "Join"):
            dll = run.build(Path(tmp) / name, name, "async")
            subprocess.run(["dotnet", dll, "async", name], timeout=90, check=True)


if __name__ == "__main__":
    check()
