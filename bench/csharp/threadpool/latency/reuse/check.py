"""Exercise a complete token cycle and a deliberately premature completion."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).parent


def check(work):
    for altered in (False, True):
        folder = work / ("altered" if altered else "normal")
        folder.mkdir(parents=True)
        project = folder / "Turn.csproj"
        project.write_text("""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <Features>runtime-async=on</Features>
    <NuGetAudit>false</NuGetAudit>
  </PropertyGroup>
</Project>""")
        source = (HERE / "Turn.cs.in").read_text()
        if source.count("int active;") != 1 or source.count("source.Reset();") != 1:
            raise ValueError("review completion source")
        source = source.replace("int active;", "int active;\n        internal short Revision => source.Version;")
        if altered:
            source = source.replace("source.Reset();", "source.Reset();\n            source.SetResult(true);")
        (folder / "Turn.cs").write_text(source)
        (folder / "Check.cs").write_text((HERE / "Check.cs.in").read_text())
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", project], check=True)
        args = ["altered"] if altered else []
        subprocess.run(["dotnet", folder / "bin/Release/net11.0/Turn.dll", *args], check=True, timeout=45)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
