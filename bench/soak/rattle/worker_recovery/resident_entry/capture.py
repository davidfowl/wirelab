"""Compare the post-#339 listener and the parked-vector candidate on the same cold plan."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..shared_idle import capture as cold

ARMS = ("shipping", "handoff")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in (*ARMS, "folder"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    with patch.object(cold, "ARMS", ARMS):
        raise SystemExit(cold.capture([args.shipping, args.handoff], args.folder, args.reverse))
