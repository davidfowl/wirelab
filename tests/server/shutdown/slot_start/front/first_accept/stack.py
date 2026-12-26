"""Force a synchronous first accept or retry and observe the launch thread."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ...run import PROJECT, ROOT, instrument
from ..variants import configure


def build(work):
    source = work / "src/csharp"
    shutil.copy(ROOT / "global.json", work)
    shutil.copytree(ROOT / "src/csharp", source, ignore=shutil.ignore_patterns("bin", "obj"))
    configure(source, "first", False)
    instrument(source / "Server.cs", [
        ("bool defer = index == 0;", "bool defer = index == 0 && !LaunchProbe.Skip;"),
        ("accepted = await listener.AcceptAsync(accepting);",
         "accepted = await LaunchProbe.Accept(listener, accepting);"),
        ("if (addresses is not null && !addresses.TryTake(index, socket.RemoteEndPoint))",
         """LaunchProbe.Admission = LaunchProbe.InCall;
                    if (addresses is not null && !addresses.TryTake(index, socket.RemoteEndPoint))"""),
    ])
    with (source / "Server.cs").open("a") as out:
        out.write("""
public static class LaunchProbe
{
    [ThreadStatic] public static bool InCall;
    public static bool Skip, Retry, InlineAttempt;
    public static bool? Admission;
    static int attempts;

    public static ValueTask<Socket> Accept(Socket listener, CancellationToken token)
    {
        if (Interlocked.Increment(ref attempts) != 1)
            return listener.AcceptAsync(token);
        InlineAttempt = InCall;
        if (Retry) throw new SocketException((int)SocketError.ConnectionAborted);
        // The caller queued a GET before launch. Deliver its socket as
        // an already-completed awaitable on this one controlled path.
        if (!listener.Poll(0, SelectMode.SelectRead)) throw new InvalidOperationException();
        return new(listener.Accept());
    }
}
""")
    app = work / "check"
    app.mkdir()
    reference = '<ItemGroup><ProjectReference Include="../src/csharp/Http11/Http11.csproj" /></ItemGroup>'
    (app / "Check.csproj").write_text(PROJECT.format(output="Exe", reference=reference))
    shutil.copy(Path(__file__).with_name("Program.cs.in"), app / "Program.cs")
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=180)
    return app / "bin/Release/net11.0/Check.dll"


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        binary = build(Path(tmp))
        for arm in ("yield", "skip"):
            for operation in ("accept", "retry"):
                for mode in ("ordinary", "graceful"):
                    subprocess.run(["dotnet", binary, arm, operation, mode], check=True, timeout=30)
