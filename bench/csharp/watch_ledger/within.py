"""Separate instrumented copy. Which cost decisions occur before the hard deadline?"""
from pathlib import Path
import shutil
import sys

from .build import change, compile_project, digest


def build(root):
    tree = root.with_name(root.name + ".tree")
    path = tree / "src/csharp/SocketWatch.cs"
    before = path.read_text()
    src = change(before, "else if (share) Interlocked.Increment(ref WatchTotals.Cost);", """else if (share)
                    {
                        // Only the first such side caused the switch to pool.
                        if (!pool)
                        {
                            long elapsed = Stopwatch.GetTimestamp() - start;
                            Interlocked.Increment(ref WatchTotals.Switch);
                            if (elapsed <= BatchTicks)
                            {
                                Interlocked.Increment(ref WatchTotals.Within);
                                if (batch.Count == 2) Interlocked.Increment(ref WatchTotals.Pair);
                            }
                        }
                        Interlocked.Increment(ref WatchTotals.Cost);
                    }""")
    src = change(src, "internal static long Found", """internal static long Switch, Within, Pair;
    internal static long Found""")
    src = change(src, "Interlocked.Read(ref Wakes)", """Interlocked.Read(ref Wakes),
        Interlocked.Read(ref Switch), Interlocked.Read(ref Within), Interlocked.Read(ref Pair)""")
    dest = root.with_name(root.name + ".within")
    dest.mkdir()
    try:
        path.write_text(src)
        print(path.name, digest(path), flush=True)
        compile_project(tree / "src/csharp/Http11", dest)
    finally:
        path.write_text(before)
    for name in ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json"):
        shutil.copy(root / name, dest)
    print("Http11.dll", digest(dest / "Http11.dll"))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
