"""Independent live-thread count in diagnostic builds. Keep the /proc result."""
from pathlib import Path
import subprocess
import sys
from tests.server.admission.probe import instrument
from .limit import limit


def run(work, policy):
    tree = work / ("watch-" + policy)
    tree.mkdir()
    with subprocess.Popen(["git", "archive", "8cca392c", "src/csharp", "tests/library/csharp",
                           "global.json", "Directory.Build.props"], stdout=subprocess.PIPE) as archive:
        subprocess.run(["tar", "-xC", tree], stdin=archive.stdout, check=True)
        if archive.wait():
            raise RuntimeError("source archive")
    src = tree / "src/csharp"
    if policy == "four":
        limit(src / "Server.cs")
    instrument(src / "SocketWatch.cs", [
        ("sealed class SocketWatch\n{", """public static class Census
{
    public static int Live;
}

sealed class SocketWatch
{"""),
        ("new Thread(body)", """new Thread(() =>
        {
            Interlocked.Increment(ref Census.Live);
            try { body(); }
            finally { Interlocked.Decrement(ref Census.Live); }
        })""")])
    project = tree / "tests/library/csharp"
    instrument(project / "WatchChecks.cs", [
        ("int threads = OperatingSystem.IsLinux() ? WatchThreads() : 0;", """int native = WatchThreads();
        int threads = Volatile.Read(ref Census.Live);
        Console.WriteLine($"native names {native} managed live {threads}");""")])
    subprocess.run(["dotnet", "build", project, "--disable-build-servers", "-c", "Release"],
                   stdout=subprocess.DEVNULL, check=True)
    for extra in ([], ["portable"]):
        print(policy, *extra, flush=True)
        subprocess.run(["dotnet", project / "bin/Release/net11.0/Checks.dll", "watch", *extra],
                       check=True, timeout=90)


if __name__ == "__main__":
    for arm in ("base", "four"):
        run(Path(sys.argv[1]).resolve(), arm)
