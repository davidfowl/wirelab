"""Cancel after the yield but before publishing to the other slots (#234)."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ....run import PROJECT, ROOT, instrument
from .variant import BROADCAST, DECISION, YIELD, configure


def instrument_stop(src):
    configure(src, "first", False)
    server = src / "Server.cs"
    wait = "await (index == 0 ? first.Task : launch)"
    instrument(server, [
        (f"if (!{wait}) return;", f"""bool decision = {wait};
            StopProbe.Decisions[index] = decision;
            if (!decision) return;"""),
        ("accepted = await listener.AcceptAsync(accepting);", """
                    Interlocked.Increment(ref StopProbe.Attempts);
                    var pending = listener.AcceptAsync(accepting);
                    if (index == 0 && !pending.IsCompleted) StopProbe.Pending.SetResult();
                    accepted = await pending;"""),
        (f"{DECISION} {YIELD} {BROADCAST}", f"""{DECISION} {YIELD}
        StopProbe.Gap.SetResult((slots, ready));
        await StopProbe.Continue.Task;
        if (StopProbe.Mode == "wrong") ready.SetResult(false);
        else if (StopProbe.Mode != "omit") {BROADCAST}
        StopProbe.Past.SetResult();"""),
    ])
    with server.open("a") as output:
        output.write("""
public static class StopProbe
{
    public static string Mode = "";
    public static bool?[] Decisions = [];
    public static int Attempts;
    const TaskCreationOptions Async = TaskCreationOptions.RunContinuationsAsynchronously;
    public static readonly TaskCompletionSource Pending = new(Async);
    public static readonly TaskCompletionSource<(Task[], TaskCompletionSource<bool>)> Gap = new(Async);
    public static readonly TaskCompletionSource Continue = new(Async);
    public static readonly TaskCompletionSource Past = new(Async);
}
""")


def build(work):
    src = work / "src/csharp"
    for name in ("global.json", "Directory.Build.props"):
        shutil.copy(ROOT / name, work)
    shutil.copytree(ROOT / "src/csharp", src, ignore=shutil.ignore_patterns("bin", "obj"))
    instrument_stop(src)
    app = work / "stop"
    app.mkdir()
    reference = '<ItemGroup><ProjectReference Include="../src/csharp/Http11/Http11.csproj" /></ItemGroup>'
    (app / "Stop.csproj").write_text(PROJECT.format(output="Exe", reference=reference))
    shutil.copy(Path(__file__).with_name("Stop.cs.in"), app / "Program.cs")
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=180)
    return app / "bin/Release/net11.0/Stop.dll"


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        binary = build(Path(tmp))
        # One process per case keeps observations from different launches separate.
        for slots in (2, 128):
            for mode in ("ordinary", "graceful"):
                for change in ("normal", "wrong", "omit"):
                    subprocess.run(["dotnet", binary, str(slots), mode, change], check=True, timeout=30)
