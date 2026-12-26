"""Bracket the first socket's deferred continuation on its actual slot."""
from unittest.mock import patch

from ....run import instrument
from ... import registration
from ...placement import capture
from ..measure import ORDER

counters = registration.counters


def brackets(src, app):
    counters(src, app)
    instrument(src / "IdleSlots.cs", [
        ("internal long Attempt, Accepted, Session;", """internal long Attempt, Accepted, Session;
        internal long Pausing, Resumed;
        internal int Worker, BeforeThread, AfterThread;"""),
    ])
    instrument(src / "Http11/Marks.cs", [
        ("public static long Register,", """public static int Launcher, Worker, BeforeThread, AfterThread;
    public static long Start, Pausing, Resumed, Register,"""),
        ("Reset() => Attempt =", """Reset()
    {
        Launcher = System.Environment.CurrentManagedThreadId;
        Worker = BeforeThread = AfterThread = 0;
        Pausing = Resumed = Attempt ="""),
        ("Written = 0;", "Written = 0;\n    }"),
    ])
    server = src / "Server.cs"
    changes = [("slot.Attempt = Stopwatch.GetTimestamp();", """slot.Worker = index;
                    slot.Pausing = slot.Resumed = 0;
                    slot.BeforeThread = slot.AfterThread = 0;
                    slot.Attempt = Stopwatch.GetTimestamp();""")]
    if "bool defer = index == 0;" in server.read_text():
        changes.append(("""using var socket = accepted;
                if (defer) { defer = false; await Task.Yield(); }""", """using var socket = accepted;
                if (defer)
                {
                    defer = false;
                    slot.BeforeThread = System.Environment.CurrentManagedThreadId;
                    slot.Pausing = Stopwatch.GetTimestamp();
                    await Task.Yield();
                    slot.Resumed = Stopwatch.GetTimestamp();
                    slot.AfterThread = System.Environment.CurrentManagedThreadId;
                }"""))
    instrument(server, changes)
    instrument(src / "Application.cs", [
        ("Marks.Session = idleSlot.Session;", """Marks.Session = idleSlot.Session;
            Marks.Worker = idleSlot.Worker;
            Marks.BeforeThread = idleSlot.BeforeThread;
            Marks.AfterThread = idleSlot.AfterThread;
            Marks.Pausing = idleSlot.Pausing;
            Marks.Resumed = idleSlot.Resumed;"""),
    ])
    # Like registration, store the marks before the next cycle can reset
    # them. Preallocate outside the process allocation bracket.
    instrument(app, [
        ("long start = Stopwatch.GetTimestamp();", "long start = Marks.Start = Stopwatch.GetTimestamp();"),
        ("var registration = new long[Cycles][];", """var handoff = new long[Cycles][];
            for (int i = 0; i < Cycles; i++) handoff[i] = new long[7];
            var registration = new long[Cycles][];"""),
        ("registration[i][1] = Marks.Bytes;", """registration[i][1] = Marks.Bytes;
                var h = handoff[i];
                h[0] = Marks.Worker;
                h[1] = Marks.Launcher;
                h[2] = Marks.BeforeThread;
                h[3] = Marks.AfterThread;
                h[4] = Marks.Pausing == 0 ? 0 : Marks.Pausing - Marks.Accepted;
                h[5] = Marks.Resumed == 0 ? 0 : Marks.Resumed - Marks.Accepted;
                h[6] = Marks.Accepted - Marks.Start;"""),
        ("registration, processAllocatedBytes", "handoff, registration, processAllocatedBytes"),
    ])


if __name__ == "__main__":
    with patch.object(registration, "counters", brackets):
        capture(ORDER, True, registration=True)
