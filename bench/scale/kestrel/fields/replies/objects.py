"""Isolate reply setup and per-call allocation in the exact library used for sockets."""
from pathlib import Path
import subprocess
import sys

from ...dated.build import compile_project, digest


def build(work):
    host = work / "tree/bench/paired/Program.cs"
    text = host.read_text()
    # Keep the exact initializer, Reply expression and Pick from the timed application.
    body = text[text.index("var bodies ="):text.index("Pick Read(")]
    body = body.replace("int size = int.Parse(args[2]);", "")
    body = body.replace("Response[]? cache =", """
long begin = GC.GetAllocatedBytesForCurrentThread();
Response[]? cache =""")
    pick = text[text.index("struct Pick"):]
    project = work / "tree/objects"
    project.mkdir(exist_ok=True)
    (project / "Objects.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <ImplicitUsings>enable</ImplicitUsings>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
    <NuGetAudit>false</NuGetAudit>
    <TieredCompilation>false</TieredCompilation>
  </PropertyGroup>
  <ItemGroup>
    <Reference Include="Http11"><HintPath>../../stock/Http11.dll</HintPath></Reference>
  </ItemGroup>
</Project>
""")
    source = """using Response = Http11.HttpResponse;

foreach (int size in new[] { 3, 65536 })
foreach (string mode in new[] { "borrow", "cache" })
foreach (int count in new[] { 64, 1, 6, 7, 8, 64, 4096 })
{
    const string Path = "/stored-body";
    var kept = new Response[count];
""" + body + """
    long start = GC.GetAllocatedBytesForCurrentThread();
    for (int i = 0; i < count; ++i)
        kept[i] = Reply("GET", Path, "example.org", new Pick { Code = i % 6 });
    long end = GC.GetAllocatedBytesForCurrentThread();
    for (int i = 0; i < count; ++i)
    {
        if (kept[i].StatusCode != 200 || !kept[i].Body.Equals(bodies[i % 6].AsMemory()))
            throw new InvalidDataException("wrong body reference");
        if (i >= 6 && ReferenceEquals(kept[i], kept[i - 6]) != (mode == "cache"))
            throw new InvalidDataException("wrong response identity");
    }
    Console.WriteLine($"{size},{mode},{count},{start-begin},{end-start}");
}
""" + pick
    (project / "Program.cs").write_text(source)
    out = work / "objects"
    compile_project(project, out)
    if digest(out / "Http11.dll") != digest(work / "stock/Http11.dll"):
        raise ValueError("library changed")
    subprocess.run(["dotnet", out / "Objects.dll"], check=True, timeout=60)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
