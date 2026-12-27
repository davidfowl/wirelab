"""Keep the dispatch fixture, PE comparison and all diagnostics outside the measured executable."""
from pathlib import Path
import shutil
import subprocess
import sys

from .build import ARMS, HERE, compile_project, digest


def inspect(root):
    folder = root / "inspect"
    folder.mkdir()
    shutil.copy(HERE / "Inspect.cs.in", folder / "Program.cs")
    shutil.copy(root / "tree/tests/library/csharp/DispatchProbe.cs", folder)
    (folder / "Inspect.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup><TargetFramework>net11.0</TargetFramework><OutputType>Exe</OutputType>
<ImplicitUsings>enable</ImplicitUsings><NuGetAudit>false</NuGetAudit></PropertyGroup>
<ItemGroup><Reference Include="Http11"><HintPath>../stock/Http11.dll</HintPath></Reference></ItemGroup>
</Project>
""")
    compile_project(folder, root / "stock/check")
    shutil.copytree(root / "stock/check", root / "early/check")
    paths = [root / arm / "Http11.dll" for arm in ARMS]
    shutil.copy(paths[1], root / "early/check")
    for path in paths:
        if digest(path) != digest(path.parent / "check" / path.name):
            raise ValueError("probe DLL")
    command = ["dotnet", root / "stock/check/Inspect.dll"]
    subprocess.run([*command, *paths], check=True)
    if subprocess.run([*command, paths[0], paths[0]]).returncode != 42:
        raise ValueError("unchanged control")


if __name__ == "__main__":
    inspect(Path(sys.argv[1]).resolve())
