"""Only disposable copies of the Linux watcher differ in the timing builds."""
from pathlib import Path
import shutil
import subprocess
import sys

from bench.scale.kestrel.dated.build import ROOT, change, compile_project, digest

HERE = Path(__file__).resolve().parent
PIN = "bd5c8d552aa2fb3dab9aadfda16d5c63dfbe01f5"
ARMS = ("stock", "prefix")
UPDATE = "if (served != 0) cost += ((Stopwatch.GetTimestamp() - start) / served - cost) / 16;"


def alter(source, observe=False):
    # A pause or the away cap starts with pool=true and executes nothing inline.
    source = change(source, "int served = 0;", "int served = 0;\n            long? handoff = null;")
    source = change(source, "                    pool = true;", """                    if (!pool) handoff = Stopwatch.GetTimestamp();
                    pool = true;""")
    if not observe:
        return change(source, UPDATE, UPDATE.replace("Stopwatch.GetTimestamp()", "(handoff ?? Stopwatch.GetTimestamp())"))
    # Separate instrumented stock rule. Read cost once for both projections.
    return change(source, UPDATE, """if (served != 0)
            {
                long prior = cost, end = Stopwatch.GetTimestamp();
                long full = prior + ((end - start) / served - prior) / 16;
                cost = full;
                if (handoff is long stop)
                {
                    long next = prior + ((stop - start) / served - prior) / 16;
                    PrefixTrace.Add([prior, served, stop - start, end - start, next, full]);
                }
            }""") + """
public static class PrefixTrace
{
    static readonly System.Collections.Generic.List<long[]> samples = new();
    internal static void Add(long[] sample)
    {
        lock (samples) if (samples.Count < 1024) samples.Add(sample);
    }
    public static long[][] Snapshot()
    {
        if (Stopwatch.Frequency != 1_000_000_000) throw new InvalidOperationException();
        lock (samples) return samples.ToArray();
    }
}
"""


def build(root):
    tree = root / "tree"
    tree.mkdir(parents=True)
    files = ["src/csharp", "comparison/boundary/csharp", "global.json", "Directory.Build.props",
             "tests/library/csharp/DispatchProbe.cs"]
    data = subprocess.check_output(["git", "archive", PIN, *files], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], check=True, input=data)
    app = tree / "comparison/boundary/csharp"
    lib = tree / "src/csharp"
    path = lib / "SocketWatch.cs"
    stock = path.read_text()
    compile_project(app, root / "stock")
    program = app / "Program.cs"
    original = program.read_text()
    shutil.copy(tree / files[-1], app)
    program.write_text('await DispatchProbe.Run(int.Parse(args[0]), args[2]);\n')
    compile_project(app, root / "stock/check")
    path.write_text(alter(stock))
    compile_project(lib / "Http11", root / "prefix")
    for name in ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json"):
        shutil.copy(root / "stock" / name, root / "prefix")
    shutil.copytree(root / "stock/check", root / "prefix/check")
    shutil.copy(root / "prefix/Http11.dll", root / "prefix/check")
    path.write_text(alter(stock, observe=True))
    program.write_text(change(change(original, "await HttpServer.ListenAsync(", "var running = HttpServer.ListenAsync("),
                              "Handle(request)));", """Handle(request)));
Console.WriteLine("ready");
if (Console.ReadLine() == "sample")
    Console.WriteLine(System.Text.Json.JsonSerializer.Serialize(PrefixTrace.Snapshot()));
await running;"""))
    compile_project(app, root / "observer")
    for arm in (*ARMS, "observer"):
        print(arm, digest(root / arm / "Http11.dll"), digest(root / arm / "Store.dll"))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
