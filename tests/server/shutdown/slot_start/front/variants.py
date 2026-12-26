"""Private #234 variants. Run after the existing startup-fault instrumentation."""
from pathlib import Path
import shutil

from .pool import AGGREGATE, configure_pool
from ..variant import GATE, LAUNCH, ROOT, instrument


def configure(src, arm, measure):
    server = src / "Server.cs"
    if server.resolve() == (ROOT / "src/csharp/Server.cs").resolve():
        raise ValueError("expected a disposable library")
    publish = "ready.SetResult(true);"
    if arm == "pool":
        configure_pool(src)
    elif arm == "signal":
        # Each parked worker owns one launch decision. No follower depends
        # on a predecessor running or completing an accept.
        slot = "internal sealed class Slot(IdleClock stamps, IdleSlots? owner = null)"
        body = Path(__file__).with_name("Signal.cs.in").read_text().strip()
        add = "internal Slot Add(int index)"
        instrument(src / "IdleSlots.cs", [
            ("using System;", "using System;\nusing System.Threading.Tasks.Sources;"),
            (slot + "\n    {", slot + " : IValueTaskSource<bool>\n    {\n        " + body),
            (add, """internal void Publish(int count, bool start)
    {
        for (int i = 0; i < count; i++) slots[i].Publish(start);
    }

    """ + add),
        ])
        instrument(server, [
            (GATE, ""),
            (LAUNCH, ""),
            ("if (!await launch)", "if (!await slot.Ready)"),
            ("ready.SetResult(false);", "idle.Publish(launched, false);"),
            (publish, "idle.Publish(launched, true);"),
        ])
        publish = "idle.Publish(launched, true);"
    elif arm == "split":
        # Both groups are released by the launcher. No worker depends on a
        # handler or a successful accept to be permitted to run or to exit.
        first = GATE.replace("var ready", "var first")
        instrument(server, [
            (GATE, GATE + "\n        " + first),
            ("if (!await launch)", "if (!await (index == 0 ? first.Task : launch))"),
            ("ready.SetResult(false);", "first.SetResult(false); ready.SetResult(false);"),
            (publish, "first.SetResult(true); " + publish),
        ])
        publish = "first.SetResult(true); " + publish
    elif arm == "first":
        # Worker zero may take one socket on the launcher's stack. Both
        # decisions still belong to the launcher. Defer all application
        # work, including a host timer on a failed accept.
        instrument(server, [
            (GATE, GATE + "\n        var first = new TaskCompletionSource<bool>();"),
            ("if (!await launch)", "if (!await (index == 0 ? first.Task : launch))"),
            ("ready.SetResult(false);", "first.SetResult(false); ready.SetResult(false);"),
            (publish, "first.SetResult(true); " + publish),
            ("while (!accepting.IsCancellationRequested)", """bool defer = index == 0;
            while (!accepting.IsCancellationRequested)"""),
            ("try { await Task.Delay(settings.AcceptRetryDelay,", """if (defer) { defer = false; await Task.Yield(); }
                    try { await Task.Delay(settings.AcceptRetryDelay,"""),
            ("using var socket = accepted;", """using var socket = accepted;
                if (defer) { defer = false; await Task.Yield(); }"""),
        ])
        publish = "first.SetResult(true); " + publish
    elif arm == "groups":
        # The launcher owns every decision. A blocked handler in one
        # group cannot prevent publication to a subsequent group.
        instrument(server, [
            (GATE, """const int GroupSize = 8;
        var groups = new TaskCompletionSource<bool>[(settings.MaxConnections + GroupSize - 1) / GroupSize];
        for (int i = 0; i < groups.Length; i++)
            groups[i] = new(TaskCreationOptions.RunContinuationsAsynchronously);
        // Await stored tasks, as the shipping gate does.
        var gates = Array.ConvertAll(groups, g => g.Task);
        void Publish(bool start)
        {
            foreach (var group in groups) group.SetResult(start);
        }"""),
            (LAUNCH, ""),
            ("if (!await launch)", "if (!await gates[index / GroupSize])"),
            ("ready.SetResult(false);", "Publish(false);"),
            (publish, "Publish(true);"),
        ])
        publish = "Publish(true);"
    elif arm == "wave":
        # Groups of 1, 2, 4, ... . The first index in each group signals
        # the next even when stop raced publication. Failure sets all
        # decisions false directly, including any partially launched group.
        loop = "while (!accepting.IsCancellationRequested)"
        instrument(server, [
            (GATE, """var groups = new TaskCompletionSource<bool>[1 + System.Numerics.BitOperations.Log2((uint)settings.MaxConnections)];
        for (int i = 0; i < groups.Length; i++)
            groups[i] = new(TaskCreationOptions.RunContinuationsAsynchronously);
        var gates = Array.ConvertAll(groups, g => g.Task);
        var ready = groups[0];"""),
            ("if (!await launch)", """int group = System.Numerics.BitOperations.Log2((uint)index + 1);
            if (!await gates[group])"""),
            ("ready.SetResult(false);", "foreach (var g in groups) g.SetResult(false);"),
            (loop, """if (System.Numerics.BitOperations.IsPow2(index + 1) && group + 1 < groups.Length)
                groups[group + 1].SetResult(true);
            """ + loop),
        ])
    elif arm == "lift":
        # Pass the slot explicitly, instead of capturing it in a nested function.
        instrument(server, [
            ("await Serve(accepted);", "await Serve(accepted, index, slot);"),
            ("async Task Serve(Socket accepted)", """}
        async Task Serve(Socket accepted, int index, IdleSlots.Slot slot)"""),
            ("        }\n        var slots = new Task[settings.MaxConnections];",
             "        var slots = new Task[settings.MaxConnections];"),
        ])
    if not measure:
        return
    shutil.copy(Path(__file__).with_name("Marks.cs.in"), src / "Http11/Marks.cs")
    start = "var idle = new IdleSlots("
    changes = [(start, "Marks.Setup = Stopwatch.GetTimestamp(); " + start)]
    if arm != "stock":
        aggregate = AGGREGATE if arm == "pool" else "pool = Task.WhenAll(slots);"
        changes += [
            (aggregate, "Marks.Pool = Stopwatch.GetTimestamp(); " + aggregate),
            (publish, "Marks.Publish = Stopwatch.GetTimestamp(); " + publish +
             " Marks.Published = Stopwatch.GetTimestamp();"),
        ]
    instrument(server, changes)
    # This GET combines its response head and body in one transport write.
    write = "await deadline.WriteAsync(transport, output.Written[headStart..]);"
    marker = "if (!hintBudgetStarted) deadline = new ResponseDeadline(lifetime, options.WriteTimeout, clock);"
    instrument(src / "Application.cs", [(marker + "\n        " + write,
        marker + """
        bool front = head.Authority == "head";
        if (front)
        {
            if (headStart != 0 || placement != BodyWrite.Combined || streaming != null)
                throw new InvalidOperationException("expected combined write");
            Marks.Write = System.Diagnostics.Stopwatch.GetTimestamp();
        }
        """ + write + """
        if (front) Marks.Written = System.Diagnostics.Stopwatch.GetTimestamp();""")])


def observe_stop(src, arm):
    if arm not in ("wave", "wave-stopFirst", "wave-falseLast"):
        raise ValueError("expected grouped launch")
    marker = "var ready = groups[0];"
    changes = [(marker, marker + " WaveLog.Groups = groups;")]
    if arm == "wave-stopFirst":
        lead = "if (System.Numerics.BitOperations.IsPow2(index + 1)"
        changes.append((lead, "if (accepting.IsCancellationRequested) return; " + lead))
    elif arm == "wave-falseLast":
        changes.append(("groups[group + 1].SetResult(true);",
                        "groups[group + 1].SetResult(group + 2 < groups.Length);"))
    instrument(src / "Server.cs", changes)
    with (src / "Server.cs").open("a") as output:
        output.write("""
public static class WaveLog
{
    public static TaskCompletionSource<bool>[] Groups = [];
}
""")


def phases(src, app):
    """Track the worker that actually serves the front GET, not the first to resume."""
    if src.resolve() == (ROOT / "src/csharp").resolve():
        raise ValueError("expected a disposable library")
    instrument(src / "IdleSlots.cs", [
        ("internal Socket? Peer;", "internal Socket? Peer; internal long Attempt, Accepted, Session;"),
    ])
    attempt = "accepted = await listener.AcceptAsync(accepting);"
    session = "await RunAsync(stream, settings, createApplication, abort, draining, slot);"
    instrument(src / "Server.cs", [
        (attempt, "slot.Attempt = Stopwatch.GetTimestamp(); " + attempt +
         " slot.Accepted = Stopwatch.GetTimestamp();"),
        (session, "slot.Session = Stopwatch.GetTimestamp(); " + session),
    ])
    instrument(src / "Http11/Marks.cs", [
        ("public static long Setup,", "public static long Attempt, Accepted, Session, Setup,"),
        ("Reset() => Setup =", "Reset() => Attempt = Accepted = Session = Setup ="),
    ])
    marker = "if (front) Marks.Written = System.Diagnostics.Stopwatch.GetTimestamp();"
    instrument(src / "Application.cs", [
        (marker, marker + """
        if (front)
        {
            Marks.Attempt = idleSlot!.Attempt;
            Marks.Accepted = idleSlot.Accepted;
            Marks.Session = idleSlot.Session;
        }"""),
    ])
    instrument(app, [("returned, done, joined", """returned, done, joined,
            attempt = Marks.Attempt, accepted = Marks.Accepted, session = Marks.Session""")])


def observe_signal(src, arm):
    # Only the Fanout build changes how a signal is delivered. Cancel
    # after signalling slot zero, before the second worker is released.
    if arm == "signal":
        alter_signal(src)
    gate = "slot.Ready" if arm == "signal" else "launch"
    # #274 checks drain separately while accept cancellation is in flight.
    # Force the same single late attempt past both gates in this control.
    late = '(index == 0 && SignalLog.Mode == "late")'
    instrument(src / "Server.cs", [
        ("while (!accepting.IsCancellationRequested)",
         f"while (!accepting.IsCancellationRequested || {late})"),
        ("if (draining.IsCancellationRequested) return;",
         f"if (draining.IsCancellationRequested && !{late}) return;"),
        (f"if (!await {gate}) return;", f"""bool decision = await {gate};
            SignalLog.Results[index] = decision;
            if (!decision) return;"""),
    ])
    with (src / "Server.cs").open("a") as output:
        output.write("""
public static class SignalLog
{
    public static string Mode = "";
    public static bool?[] Results = [];
    public static System.Action? Resume;
}
""")


def alter_signal(src):
    instrument(src / "IdleSlots.cs", [
        ("for (int i = 0; i < count; i++) slots[i].Publish(start);", """for (int i = 0; i < count; i++)
        {
            if (SignalLog.Mode == "skipLast" && i == count - 1)
                SignalLog.Resume = () => slots[count - 1].Publish(start);
            else
                slots[i].Publish(start && !(SignalLog.Mode == "falseLast" && i == count - 1));
            Hooks.Fail("between", i);
        }"""),
    ])
