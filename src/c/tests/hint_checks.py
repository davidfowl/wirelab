"""Run the unchanged socket and failure observers on the C connection."""
import sys

from tests.library import early_hints, handlers

handlers.APPS["c"] = ([sys.argv[1]], 0)
early_hints.run("c")
