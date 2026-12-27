"""Use the original store timing protocol only after the tier and progress checks."""
from pathlib import Path
import sys

from bench.csharp.early_tier.run import capture, pins
from .control import replay
from .layout import inspect


if __name__ == "__main__":
    root, client, controls = (Path(p).resolve() for p in sys.argv[1:])
    replay(controls, pins(root))
    inspect(root)
    capture(root, client)
