"""Use the shared-stage cold workload with the two visit-reader capacities."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..shared_idle import capture as cold
from ..visit import probe


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eight", type=Path)
    parser.add_argument("four", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    with patch.object(cold, "ARMS", tuple(probe.ARMS)):
        raise SystemExit(cold.capture([args.eight, args.four], args.folder, args.reverse))
