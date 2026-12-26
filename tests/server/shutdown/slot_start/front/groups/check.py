"""Observe each worker's actual decision during an eight-slot launch."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ...run import ROOT, build, instrument


def observe(src, app):
    if src.resolve() == (ROOT / "src/csharp").resolve():
        raise ValueError("expected a disposable library")
    shutil.copy(ROOT / "tests/library/csharp/ScheduleContext.cs", app.parent)
    server = src / "Server.cs"
    instrument(server, [
        ("if (!await groups[index / GroupSize].Task) return;", """var gate = groups[index / GroupSize];
            if (GroupLog.Swap && index < 16) gate = groups[1 - index / GroupSize];
            GroupLog.Selected[index] = gate;
            bool start = await gate.Task;
            GroupLog.Results[index] = start;
            if (!start) return;"""),
        ("foreach (var group in groups) group.SetResult(start);", """GroupLog.Gates = groups;
            foreach (var group in groups)
            {
                if (group == groups[^1] && GroupLog.SkipLast) continue;
                if (group == groups[^1] && GroupLog.FalseLast) group.SetResult(false);
                else group.SetResult(start);
                if (group == groups[0]) Hooks.Fail("between", 0);
            }"""),
    ])
    with server.open("a") as output:
        output.write("""
public static class GroupLog
{
    public static TaskCompletionSource<bool>[] Gates = [];
    public static TaskCompletionSource<bool>[] Selected = [];
    public static bool?[] Results = [];
    public static bool SkipLast, FalseLast, Swap;
}
""")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        binary = build(Path(tmp) / "groups", "Groups", "groups")
        result = subprocess.run(["dotnet", binary], check=True, text=True,
                                stdout=subprocess.PIPE, timeout=180)
        expected = [f"slots={n} graceful={graceful} mode={mode}"
                    for n in (1, 7, 8, 9, 16, 17, 128) for graceful in (False, True)
                    for mode in ("stop", "aggregate", "falseLast", "skipLast", "skipRollback", "swap")
                    if n > 16 or mode != "swap"
                    if n > 8 or mode in ("stop", "aggregate")]
        if result.stdout.splitlines() != expected:
            raise ValueError("incomplete group controls")
        print(f"Checked {len(expected)} group schedules")
