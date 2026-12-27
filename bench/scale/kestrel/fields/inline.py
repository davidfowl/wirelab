"""Link the identical library used in the socket trials into the synchronous stream probe."""
from pathlib import Path
import shutil
import subprocess
import sys

from .build import PIN, HERE
from ..dated.build import ROOT, compile_project, digest


def inline(folder):
    project = folder / "tree/bench/inline"
    project.mkdir(exist_ok=True)
    library = folder / "stock/Http11.dll"
    (project / "Inline.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
    <NuGetAudit>false</NuGetAudit>
    <TieredCompilation>false</TieredCompilation>
  </PropertyGroup>
  <ItemGroup>
    <Reference Include="Http11"><HintPath>../../../stock/Http11.dll</HintPath></Reference>
  </ItemGroup>
</Project>
""")
    fixture = "tests/library/csharp/TestConnection.cs"
    (project / "TestConnection.cs").write_bytes(subprocess.check_output(
        ["git", "show", f"{PIN}:{fixture}"], cwd=ROOT))
    shutil.copy(HERE / "Inline.cs.in", project / "Program.cs")
    out = folder / "inline"
    compile_project(project, out)
    if digest(out / "Http11.dll") != digest(library):
        raise ValueError("library changed")
    print(digest(library))


if __name__ == "__main__":
    inline(Path(sys.argv[1]).resolve())
