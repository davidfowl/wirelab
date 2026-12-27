"""Compare two handoffs at the session boundary in disposable server copies."""
from pathlib import Path
import shutil
import sys

from ....idle_buffers.build import build_probe
from ....idle_buffers.capacity.build import HERE, build_client
from ..handoff import PRODUCER

BEFORE = """token.ThrowIfCancellationRequested();
                CheckBodyClock();
                if (handling != BodyHandling.Pull)"""
OWNER = "// One instance owns the unread bytes"
RETURN = """            success = true;
        }
        finally
        {
            lock (gate)"""
BACK = """            // A successful transport write may have completed on
            // the inline loop. Keep writer ownership until we return to
            // the pool, including the deadline check after that wait.
            if (!Thread.CurrentThread.IsThreadPoolThread)
            {
                await Task.Yield();
                deadline.Check();
                link?.Token.ThrowIfCancellationRequested();
            }
            success = true;
        }
        finally
        {
            lock (gate)"""


def changes(mode):
    if mode not in ("early", "reuse"):
        raise ValueError(mode)
    post = "Task.Yield()" if mode == "early" else "turn.Next()"
    edits = [
        ("Server.cs", BEFORE, f"""// Queue under the original request budget, immediately
                // before cancellation and elapsed time are checked again.
                if (app is BufferedApplication && !Thread.CurrentThread.IsThreadPoolThread)
                    await {post};
                {BEFORE}"""),
        ("HttpResponseBody.cs", PRODUCER,
         "if (!Thread.CurrentThread.IsThreadPoolThread) await Task.Yield();\n            " + PRODUCER),
        ("HttpResponseBody.cs", RETURN, BACK),
    ]
    if mode == "reuse":
        turn = Path(__file__).with_name("Turn.cs.in").read_text()
        edits.append(("Wire.cs", OWNER, turn + "\n" + OWNER))
    return edits


def build(work):
    build_client(work)
    files = [HERE / "Program.cs.in", HERE / "Boundary.cs.in"]
    for mode in ("stock", "early", "reuse"):
        tree = work / mode
        build_probe(tree, files, [] if mode == "stock" else changes(mode))
        for name in ("Checks.dll", "Checks.deps.json", "Checks.runtimeconfig.json"):
            shutil.copy(work / "checks" / name, tree / "publish")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
