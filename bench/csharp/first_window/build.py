"""Build stock, immediate and a separately gated observer in a private tree."""
from pathlib import Path
import shutil
import subprocess
import sys

from bench.scale.kestrel.dated.build import ROOT, change, compile_project, digest

PIN = "5da678dcbfa269fc13f4b841d9062c6c321062d9"
ARMS = ("stock", "first")
# The first Consume takes only the initial hint. Try records whether the
# receive filled its window, just as on an ordinary positive-size read.
SIDE = """        internal bool First(Memory<byte> into, CancellationToken token, out int count)
        {
            token.ThrowIfCancellationRequested();
            destination = into;
            try
            {
                Consume();
                if (!Try(out count, out var error)) return false;
                if (error != null) throw error;
                return true;
            }
            finally { destination = default; }
        }

"""

WINDOW = """    bool FirstWindow()
    {
        if (idleSlot == null || transport is not WatchedStream socket || late != null) return false;
        token.ThrowIfCancellationRequested();
        if (!socket.Reader.First(ReadWindow, token, out int count))
        {
            ReleaseBuffers();
            return false;
        }
        if (count == 0) throw new EndOfStreamException();
        end = count;
        Arrive();
        return true;
    }

"""

# Only enabled during allocation sampling in separate processes.
SAMPLE = """if (args.Length == 3)
{
    var thread = new Thread(() =>
    {
        while (Console.ReadLine() != null)
            Console.WriteLine(GC.GetTotalAllocatedBytes(precise: true));
    }) { IsBackground = true };
    thread.Start();
}
"""


def edit(path, old, new):
    path.write_text(change(path.read_text(), old, new))


def build(root):
    tree = root / "tree"
    tree.mkdir(parents=True)
    files = ["src/csharp", "comparison/boundary/csharp", "global.json", "Directory.Build.props"]
    data = subprocess.check_output(["git", "archive", PIN, *files], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], check=True, input=data)
    app, lib = tree / "comparison/boundary/csharp", tree / "src/csharp"
    edit(app / "Program.cs", "await HttpServer.ListenAsync", SAMPLE + "await HttpServer.ListenAsync")
    compile_project(app, root / "stock")
    entry = "        internal ValueTask<int> Read(Memory<byte> into, CancellationToken token)"
    edit(lib / "SocketWatch.cs", entry, SIDE + entry)
    entry = "    async ValueTask Fill()"
    edit(lib / "Wire.cs", entry, WINDOW + entry)
    edit(lib / "Server.cs", "                await Fill();\n                var line =",
         "                if (used != 0 || !FirstWindow()) await Fill();\n                var line =")
    for arm in ("first", "trace"):
        if arm == "trace":
            start = "        if (!socket.Reader.First(ReadWindow"
            edit(lib / "Wire.cs", start, """        Console.WriteLine("before");
        if (Console.ReadLine() == "bypass") return false;
""" + start)
            edit(lib / "Wire.cs", "            ReleaseBuffers();\n            return false;",
                 """            ReleaseBuffers();
            if (input.Length != 0) throw new Exception("held input");
            Console.WriteLine("returned");
            return false;""")
            edit(lib / "Wire.cs", "        end = count;", """        Console.WriteLine("positive");
        end = count;""")
            edit(lib / "IdleSlots.cs", "            pending ??=", """            Console.WriteLine("waiting");
            pending ??=""")
        compile_project(lib / "Http11", root / arm)
        for name in ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json"):
            shutil.copy(root / "stock" / name, root / arm)
    for arm in (*ARMS, "trace"):
        print(arm, digest(root / arm / "Http11.dll"), flush=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
