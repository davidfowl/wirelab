"""Compile stock once, keep its store byte-identical and replace only Http11.dll."""
from pathlib import Path
import shutil
import subprocess
import sys

from bench.scale.kestrel.dated.build import ROOT, change, compile_project, digest

PIN = "9624ea8b57ac381f2b9e5a13913d99430c9c2048"
HERE = Path(__file__).resolve().parent
ARMS = ("stock", "vote")

RULE = """    static int RecordCost(int votes, long ticks, int served) =>
        served == 0 ? votes : ((votes << 1) & 15) | (ticks / served > HandTicks ? 1 : 0);

    static bool Share(int votes) => votes is 7 or 11 or 13 or 14 or 15;"""


def candidate(source):
    source = change(source, """    // What a request cost lately. Only the thread with the watch uses it.
    long cost;""", RULE)
    source = change(source, "        holder = Myself();", """        int votes = 0;
        holder = Myself();""")
    source = change(source, "bool share = cost > HandTicks;", "bool share = Share(votes);")
    source = change(source,
                    "if (served != 0) cost += ((Stopwatch.GetTimestamp() - start) / served - cost) / 16;",
                    "if (served != 0) votes = RecordCost(votes, Stopwatch.GetTimestamp() - start, served);")
    # Only the independent control executable sets this switch, before startup.
    return change(source, "        Start(() => Watch(current));\n        Start(StandBy);",
                  """        Start(() => Watch(current));
        if (!AppContext.TryGetSwitch("Bench.NoStandBy", out bool disabled) || !disabled)
            Start(StandBy);""")


def build(root):
    tree = root / "tree"
    tree.mkdir(parents=True)
    probe = "tests/library/csharp/DispatchProbe.cs"
    files = ["src/csharp", "comparison/boundary/csharp", "global.json", "Directory.Build.props", probe]
    data = subprocess.check_output(["git", "archive", PIN, *files], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], check=True, input=data)
    app, lib = tree / "comparison/boundary/csharp", tree / "src/csharp"
    compile_project(app, root / "stock")
    # Keep the exact original store for the two ordinary workloads.
    # A different executable adds dispatch, selector and computation controls.
    shutil.copy(tree / probe, app / "DispatchProbe.cs")
    program = app / "Program.cs"
    source = change(program.read_text(), "var items =", (HERE / "Control.cs.in").read_text() + "var items =")
    program.write_text(change(source, """    if (request.Method is "GET" or "HEAD")
    {""", """    if (request.Method is "GET" or "HEAD")
    {
        long start = System.Diagnostics.Stopwatch.GetTimestamp();
        while (System.Diagnostics.Stopwatch.GetElapsedTime(start).TotalMicroseconds < 80) { }"""))
    compile_project(app, root / "control")
    path = lib / "SocketWatch.cs"
    path.write_text(candidate(path.read_text()))
    compile_project(lib / "Http11", root / "vote")
    for arm in ARMS:
        for kind in ("", "control"):
            dest = root / arm / kind
            if kind:
                dest.mkdir()
                shutil.copy(root / arm / "Http11.dll", dest)
            else:
                if arm == "stock":
                    continue
            for name in ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json"):
                shutil.copy(root / (kind or "stock") / name, dest)
        print(arm, digest(root / arm / "Http11.dll"), flush=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
