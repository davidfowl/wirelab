"""Time only the stored launch and the captured-context owner on temporary copies."""
import argparse
from functools import partial
import platform
from unittest.mock import patch

from tests.server.admission.probe import instrument
from ... import variant
from ...reader.wait import capture as wait
from ..check import CAPTURED


def counters(src, app, *, labelled=False, detached=False):
    wait.broadcasts(src, app)
    server = (src / "Server.cs").read_text()
    split = "var first = new TaskCompletionSource<bool>();" in server
    gate = "if (!await (index == 0 ? first.Task : launch))" if split else "if (!await launch)"
    if (server.count("ready.Task") != 1 or server.count(gate) != 1
            or server.count(CAPTURED) != int(split) or server.count("ConfigureAwaitOptions.ForceYielding") != int(split)
            or "runtime-async=on" not in (src / "Http11/Http11.csproj").read_text()):
        raise ValueError("unexpected launch variant")
    if not labelled:
        bind(src, app, split, detached)
    # Check outside the timed bracket. Record the branch actually compiled
    # in the listener output, independently of the Python run label.
    start = "long start = Marks.Start = Stopwatch.GetTimestamp();"
    name = "captured" if split else "stored"
    instrument(app, [
        (start, """if (SynchronizationContext.Current != null || TaskScheduler.Current != TaskScheduler.Default)
            throw new InvalidOperationException("unexpected launch context");
        """ + start),
        ("serverGC = System.Runtime.GCSettings.IsServerGC,",
         f'launch = "{name}", serverGC = System.Runtime.GCSettings.IsServerGC,'),
    ])


def bind(src, app, split, detached=False):
    # C# folds the same constant into the library await and its getter.
    # The separate assembly must read the getter, not inline the constant.
    options = "None"
    if split:
        options = "ForceYielding"
        if not detached:
            options += " | System.Threading.Tasks.ConfigureAwaitOptions.ContinueOnCapturedContext"
        instrument(src / "Server.cs", [
            (CAPTURED, "await Task.CompletedTask.ConfigureAwait(Marks.OwnerOptions);"),
        ])
    instrument(src / "Http11/Marks.cs", [
        ("public static class Marks\n{", """public static class Marks
{
    internal const System.Threading.Tasks.ConfigureAwaitOptions OwnerOptions =
        System.Threading.Tasks.ConfigureAwaitOptions.""" + options + """;
    public static int Owner => (int)OwnerOptions;"""),
    ])
    instrument(app, [("releases, handoff,", "ownerOptions = Marks.Owner, releases, handoff,")])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labelled", action="store_true", help="reproduce the initial label-only series")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("requires Linux x86-64 recvfrom")
    with (patch.object(variant, "YIELD", CAPTURED), variant.candidate(),
          patch.object(wait.registration, "counters", partial(counters, labelled=args.labelled)),
          patch.object(wait.placement, "measure", wait.measure)):
        wait.placement.capture(wait.ORDER, True, registration=True)
