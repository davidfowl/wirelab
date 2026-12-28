"""Use the previous controlled two-piece workload with the later split."""
from pathlib import Path
import sys
from unittest.mock import patch

from ..fragment import run as prior
from .edit import edit

if __name__ == "__main__":
    with patch.object(prior, "edit", edit):
        prior.run(sys.argv[1], Path(sys.argv[2]).resolve())
