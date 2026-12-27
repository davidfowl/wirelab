"""Build the same disposable instrumented host for all three launch choices."""
from pathlib import Path
import shutil
import subprocess
import sys

from ..variants import ROOT, instrument

COLD = Path(__file__).resolve().parents[1] / "cold"


def build(folder):
    folder.mkdir()
    src = folder / "src/csharp"
    host = folder / COLD.relative_to(ROOT)
    for source, target in ((ROOT / "src/csharp", src), (COLD, host)):
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("bin", "obj", "*.jsonl"))
    for name in ("Directory.Build.props", "global.json"):
        shutil.copy(ROOT / name, folder)
    (src / "Http11/Entry.cs").write_text("""
public static class Entry
{
    public static long Accepted, Opening, Opened, Session;
    public static bool Watched, Prepared;
    public static void Prepare() => Prepared = SocketWatch.Shared != null;
}
""")
    instrument(src / "IdleSlots.cs", [
        ("internal Socket? Peer;", """internal Socket? Peer;
        internal long Accepted, Opening, Opened, Session;
        internal bool Watched;"""),
    ])
    accept = "accepted = await listener.AcceptAsync(accepting);"
    watch = "Stream? watched = SocketWatch.TryOpen(socket);"
    serve = "await RunAsync(stream, settings, createApplication, abort, draining, slot);"
    instrument(src / "Server.cs", [
        (accept, accept + " slot.Accepted = Stopwatch.GetTimestamp();"),
        (watch, "slot.Opening = Stopwatch.GetTimestamp(); " + watch +
         " slot.Opened = Stopwatch.GetTimestamp(); slot.Watched = watched != null;"),
        (serve, "slot.Session = Stopwatch.GetTimestamp(); " + serve),
    ])
    marker = "if (!hintBudgetStarted) deadline = new ResponseDeadline(lifetime, options.WriteTimeout, clock);"
    instrument(src / "Application.cs", [(marker, marker + """
        if (head.Authority == "head")
        {
            Entry.Accepted = idleSlot!.Accepted;
            Entry.Opening = idleSlot.Opening;
            Entry.Opened = idleSlot.Opened;
            Entry.Session = idleSlot.Session;
            Entry.Watched = idleSlot.Watched;
        }""")])
    instrument(host / "Program.cs", [
        ("var target = Serve(queued);", """string mode = Environment.GetEnvironmentVariable("FRONT_WATCH")!;
if (mode == "portable") AppContext.SetSwitch("Http11.PortableSockets", true);
if (mode == "early") Entry.Prepare();
var target = Serve(queued);"""),
        ("prep, target, cpu,", "prep, target, mode, Entry.Watched, Entry.Prepared, cpu,"),
        ("offer, start, returned,", "offer, start, returned, Entry.Accepted, Entry.Opening, Entry.Opened, Entry.Session,"),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"], cwd=host, check=True)
    return host / "bin/Release/net11.0"


if __name__ == "__main__":
    print(build(Path(sys.argv[1]).resolve()))
