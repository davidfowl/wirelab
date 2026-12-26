"""Bracket deferred publication separately from the initial permission to accept."""
from unittest.mock import patch

from ....run import instrument
from ... import registration
from ...placement import capture
from ..handoff.capture import brackets
from ..measure import ORDER
from .variant import candidate


def broadcasts(src, app):
    brackets(src, app)
    instrument(src / "Http11/Marks.cs", [
        ("public static long Start,", "public static long Followers, Broadcast, Start,"),
        ("Pausing = Resumed = Attempt =", "Followers = Broadcast = Pausing = Resumed = Attempt ="),
    ])
    instrument(app, [
        ("var handoff = new long[Cycles][];", """var releases = new long[Cycles][];
            for (int i = 0; i < Cycles; i++) releases[i] = new long[3];
            var handoff = new long[Cycles][];"""),
        ("h[6] = Marks.Accepted - Marks.Start;", """h[6] = Marks.Accepted - Marks.Start;
                var pair = releases[i];
                pair[0] = Marks.Followers == 0 ? 0 : Marks.Followers - Marks.Start;
                pair[1] = Marks.Broadcast == 0 ? 0 : Marks.Broadcast - Marks.Start;
                pair[2] = Marks.Publish - Marks.Start;"""),
        ("handoff, registration,", """serverGC = System.Runtime.GCSettings.IsServerGC,
                releases, handoff, registration,"""),
    ])


if __name__ == "__main__":
    with candidate(), patch.object(registration, "counters", broadcasts):
        capture(ORDER, True, registration=True)
