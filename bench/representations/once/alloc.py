"""Separate instrumented loopback pass for the .NET GC and Rust allocator."""
import argparse
import csv
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .run import CASES, PORT, drive, server

# Count complete intervals from handler entrance to handler entrance.
# In one lane, both boundaries are the first request on a fresh connection.
CS = """
file static class Meter
{
    static long start;
    static int calls;
    public static void Visit()
    {
        int current = System.Threading.Interlocked.Increment(ref calls);
        if (current == 1025) System.Threading.Interlocked.Exchange(ref start, GC.GetTotalAllocatedBytes(true));
        if (current == 5121)
        {
            long end = GC.GetTotalAllocatedBytes(true);
            Console.Error.WriteLine(end - System.Threading.Interlocked.Read(ref start));
        }
    }
}
"""
RS = """
static REQUESTS: AtomicUsize = AtomicUsize::new(0);
static START: AtomicUsize = AtomicUsize::new(0);
fn visit() {
    match REQUESTS.fetch_add(1, std::sync::atomic::Ordering::SeqCst) {
        1024 => START.store(snapshot().2, std::sync::atomic::Ordering::SeqCst),
        5120 => eprintln!("{}", snapshot().2 - START.load(std::sync::atomic::Ordering::SeqCst)),
        _ => {}
    }
}
"""


def build(root, binaries, folder, engine):
    if engine == "csharp":
        source = (root / "examples/csharp/Program.cs").read_text()
        marker = "    var response = (request.Method, request.Path) switch"
        assert source.count(marker) == 1
        (folder / "Program.cs").write_text(source.replace(marker, "    Meter.Visit();\n" + marker) + CS)
        (folder / "Count.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup><TargetFramework>net11.0</TargetFramework><OutputType>Exe</OutputType>
<ImplicitUsings>enable</ImplicitUsings><NuGetAudit>false</NuGetAudit></PropertyGroup>
<ItemGroup><Reference Include="Http11"><HintPath>Http11.dll</HintPath></Reference></ItemGroup></Project>""")
        (folder / "Http11.dll").write_bytes((binaries / "csharp/Http11.dll").read_bytes())
        subprocess.run(["dotnet", "build", folder, "-c", "Release"], check=True, stdout=sys.stderr)
        return ["dotnet", folder / "bin/Release/net11.0/Count.dll"]
    source = (root / "src/rattle/examples/hello.rs").read_text()
    marker = "    match (request.method.as_str(), request.path()) {"
    assert source.count(marker) == 1
    allocator = Path(__file__).resolve().parents[1] / "rattle/alloc.rs"
    rust = folder / "count.rs"
    rust.write_text(source.replace(marker, "    visit();\n" + marker) + allocator.read_text() + RS)
    subprocess.run(["rustc", "--edition=2024", "-O", "--extern", f"http11={binaries}/libhttp11.rlib",
                    rust, "-o", folder / "count"], check=True)
    return [folder / "count"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("builds", type=Path, help="contains before and after from build.sh")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["engine", "build", "case", "repeat", "bytes_per_exchange"])
    for engine in ["rust", "csharp"]:
        for version, root in [("before", args.baseline), ("after", Path.cwd())]:
            with TemporaryDirectory() as work:
                folder = Path(work)
                cmd = build(root, args.builds / version, folder, engine)
                for case in CASES:
                    for repeat in range(2):
                        with (folder / "result").open("w+b") as log:
                            env = dict(os.environ, DOTNET_TieredCompilation="0")
                            with server([*cmd, str(PORT)], PORT, env=env, stderr=log):
                                drive(case, 81)
                            log.seek(0)
                            count = int(log.read())
                        out.writerow([engine, version, case, repeat, round(count/4096, 2)])
                        sys.stdout.flush()


if __name__ == "__main__":
    main()
