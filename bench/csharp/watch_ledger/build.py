"""Count private copies of real watch decisions. Keep selector predicates and ordering."""
from pathlib import Path
import shutil
import subprocess
import sys

from bench.scale.kestrel.dated.build import ROOT, change, compile_project, digest

PIN = "9eb7bbdda0f8e744e64f89ca693f07e546209d46"
HERE = Path(__file__).resolve().parent


def instrument(src):
    def before(anchor, extra):
        nonlocal src
        src = change(src, anchor, extra + "\n" + anchor)

    before("        holder = Myself();", "        Interlocked.Increment(ref WatchTotals.Watches);")
    before("            Volatile.Write(ref batch.Next, 0);", """            Interlocked.Add(ref WatchTotals.Found, batch.Count);
            Interlocked.Increment(ref WatchTotals.Batches);""")
    src = change(src, "!= 0) call.Release();", """!= 0)
            {
                call.Release();
                Interlocked.Increment(ref WatchTotals.Wakes);
            }""")
    src = change(src, "bool pool = start < Volatile.Read(ref pausedUntil) ||",
                 """bool paused = start < Volatile.Read(ref pausedUntil);
            bool pool = paused ||""")
    before("                    pool = true;", """                    if (served == 0)
                    {
                        if (paused) Interlocked.Increment(ref WatchTotals.Pause);
                        else Interlocked.Increment(ref WatchTotals.Limit);
                    }
                    else if (share) Interlocked.Increment(ref WatchTotals.Cost);
                    else Interlocked.Increment(ref WatchTotals.Budget);""")
    before("                side.Execute();", "                Interlocked.Increment(ref WatchTotals.Direct);")
    before("            // Somebody else has the watch now.", "            Interlocked.Increment(ref WatchTotals.Returned);")
    before("        if (Sleeps(holder))", "        if (!WatchTotals.Forget) Interlocked.Increment(ref WatchTotals.Replaced);")
    before("            pauseMs = Stopwatch.", "            Interlocked.Increment(ref WatchTotals.Sleeping);")
    src = change(src, "while (current.Take() is { } side) ThreadPool.UnsafeQueueUserWorkItem(side, preferLocal: false);",
                 """while (current.Take() is { } side)
        {
            Interlocked.Increment(ref WatchTotals.Drain);
            ThreadPool.UnsafeQueueUserWorkItem(side, preferLocal: false);
        }""")
    before("            if (TryReported(out int count", """            if (Thread.CurrentThread.IsThreadPoolThread) Interlocked.Increment(ref WatchTotals.Pool);
            else Interlocked.Increment(ref WatchTotals.Local);
            if (this is WatchedStream.ReadSide) Interlocked.Increment(ref WatchTotals.Reads);
            else Interlocked.Increment(ref WatchTotals.Writes);""")
    return src + "\n" + (HERE / "Counters.cs.in").read_text()


def build(root):
    tree = root.with_name(root.name + ".tree")
    tree.mkdir(parents=True)
    probe = "tests/library/csharp/DispatchProbe.cs"
    files = ["src/csharp", "comparison/boundary/csharp", "global.json", "Directory.Build.props", probe]
    data = subprocess.check_output(["git", "archive", PIN, *files], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], check=True, input=data)
    app = tree / "comparison/boundary/csharp"
    shutil.copy(tree / probe, app)
    watch = tree / "src/csharp/SocketWatch.cs"
    watch.write_text(instrument(watch.read_text()))
    program = app / "Program.cs"
    src = change(program.read_text(), "var items =", """if (args.Length == 3 && args[1] == "--dispatch")
{
    if (Environment.GetEnvironmentVariable("MISS_TAKEOVER") == "1") WatchTotals.DropTakeovers();
    await DispatchProbe.Run(int.Parse(args[0]), args[2]);
    File.WriteAllText(Environment.GetEnvironmentVariable("COUNTERS")!, WatchTotals.Quiet());
    return;
}
var items =""")
    src = change(src, "await HttpServer.ListenAsync(", "var running = HttpServer.ListenAsync(")
    program.write_text(change(src, "Handle(request)));", """Handle(request)));
Console.WriteLine("ready");
while (Console.ReadLine() == "sample") Console.WriteLine(WatchTotals.Quiet());
await running;"""))
    compile_project(app, root)
    for f in [watch, program, root / "Http11.dll", root / "Store.dll"]:
        print(f.name, digest(f))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
