"""Yield once after the irrevocable launch decision in a disposable library."""
from contextlib import contextmanager
from unittest.mock import patch
import shutil

from .... import run
from ... import check, variants
from .. import stack

DECISION = "first.SetResult(true);"
YIELD = "await Task.CompletedTask.ConfigureAwait(ConfigureAwaitOptions.ForceYielding);"
BROADCAST = "ready.SetResult(true);"
original = variants.configure
project = run.project


def configure(src, arm, measure):
    original(src, arm, measure)
    if arm == "first":
        # Keep the old publication bracket synchronous. The async owner
        # may return to the host before signalling the remaining workers.
        prefix = DECISION
        extra = ""
        if measure:
            prefix += " Marks.Published = Stopwatch.GetTimestamp();"
            extra = "Marks.Followers = Stopwatch.GetTimestamp(); "
        tail = " Marks.Published = Stopwatch.GetTimestamp();" if measure else ""
        completed = " Marks.Broadcast = Stopwatch.GetTimestamp();" if measure else ""
        run.instrument(src / "Server.cs", [
            (DECISION + " " + BROADCAST + tail,
             f"{prefix} {YIELD} {extra}{BROADCAST}{completed}"),
        ])


def server_project(root, name, reference=""):
    shutil.copy(run.ROOT / "Directory.Build.props", root)
    return project(root, name, reference)


@contextmanager
def candidate():
    with (patch.object(variants, "configure", configure),
          patch.object(check, "configure", configure),
          patch.object(stack, "configure", configure),
          patch.object(run, "project", server_project)):
        yield
