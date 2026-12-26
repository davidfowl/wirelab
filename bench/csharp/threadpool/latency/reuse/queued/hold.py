"""Block one real worker in an experimental server copy. Never time this build."""
from pathlib import Path
import sys

from .....idle_buffers.build import ROOT, build_probe
from ..build import OWNER
from .build import edits

HERE = Path(__file__).parent
VERSIONS = ("guarded", "no-token", "no-clock")
GATE = """public static class QueueGate
{
    public static readonly ManualResetEventSlim Entered = new(), Release = new();
    public static Action? BeforeHandler;

    public static void Wait()
    {
        if (Entered.IsSet) throw new InvalidOperationException("Second turn");
        Entered.Set();
        if (!Release.Wait(TimeSpan.FromSeconds(10))) throw new TimeoutException("Worker release");
    }
}
"""
GUARD = """token.ThrowIfCancellationRequested();
                CheckBodyClock();
                if (handling != BodyHandling.Pull)"""


def instrumentation(version):
    if version not in VERSIONS:
        raise ValueError(version)
    post = "static item => item.source.SetResult(true)"
    call = "var operation = buffered.Handler(request!, token);"
    # Test the posted branch even if the receive already resumed on a pool worker.
    dispatch = "if (app is BufferedApplication && !Thread.CurrentThread.IsThreadPoolThread)"
    result = edits("both") + [
        ("Wire.cs", OWNER, GATE + "\n" + OWNER),
        ("Wire.cs", post, "static item => { QueueGate.Wait(); item.source.SetResult(true); }"),
        ("Server.cs", dispatch, "if (app is BufferedApplication)"),
        ("Application.cs", call, "QueueGate.BeforeHandler?.Invoke();\n                " + call),
    ]
    if version != "guarded":
        remove = "token.ThrowIfCancellationRequested();" if version == "no-token" else "CheckBodyClock();"
        result.append(("Server.cs", GUARD, GUARD.replace(remove, "")))
    return result


def build(work):
    work.mkdir(parents=True, exist_ok=True)
    clock = work / "ManualClock.cs.in"
    clock.write_text("#nullable enable\n" + (ROOT / "tests/library/csharp/ManualClock.cs").read_text())
    for version in VERSIONS:
        build_probe(work / version, [HERE / "Queue.cs.in", clock], instrumentation(version))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
