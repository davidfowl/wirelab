"""Exercise both owner yields against the unchanged stop-in-the-gap checks."""
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import stop, variant
from .check import CAPTURED


def run(work, owner):
    # The stop probe imports YIELD by value and the generator reads
    # variant.YIELD. Change both so the hook checks exactly this source.
    with patch.object(variant, "YIELD", owner), patch.object(stop, "YIELD", owner):
        binary = stop.build(work)
    text = (work / "src/csharp/Server.cs").read_text()
    if text.count(owner) != 1 or text.count("ready.Task") != 1:
        raise ValueError("owner or launch task changed")
    for slots in (2, 128):
        for mode in ("ordinary", "graceful"):
            for change in ("normal", "wrong", "omit"):
                subprocess.run(["dotnet", binary, str(slots), mode, change], check=True, timeout=30)


if __name__ == "__main__":
    for owner in (variant.YIELD, CAPTURED):
        with TemporaryDirectory() as tmp:
            print(owner, flush=True)
            run(Path(tmp), owner)
