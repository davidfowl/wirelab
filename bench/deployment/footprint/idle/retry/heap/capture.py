"""Repeat the two-order session census with a private candidate."""
import os
from pathlib import Path
import resource
import sys
from unittest.mock import patch

from ...session.heap import capture as census
from ..edit import edit


def build(root, candidate=edit, name="retry"):
    def apply(tree, arm):
        if arm != "stock":
            candidate(tree)

    with patch.object(census, "ARMS", ("stock", name)), patch.object(census, "edit", apply):
        census.build(root)


def measure(root, name="retry"):
    with patch.object(census, "ARMS", ("stock", name)):
        census.capture(root)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    {"build": build, "capture": measure}[sys.argv[1]](Path(sys.argv[2]).resolve())
