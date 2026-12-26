"""Run from the repository root on Linux x64 with the .NET 11 SDK."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REV = "004050a"


def source(name):
    return subprocess.check_output(["git", "show", f"{REV}:src/csharp/{name}.cs"], text=True)


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start)]


def build(work):
    # Keep the two complete shipped slices, varying just the two conditions.
    original = source("Server")
    path = work / "Server.cs"
    path.write_text(original)
    subprocess.run(["patch", "-s", "-d", work, "-p3", "-i", HERE / "trial.patch"], check=True)
    trial = path.read_text()
    shared = section(trial, "    const string AlphaNumeric", "    // RFC 9110 §§5.1")
    shared += section(trial, "    static (int First, int Second)", "    static (string Method, string Target")
    start = "    static (string Method, string Target"
    end = "    [AsyncMethodBuilder"
    base = section(original, start, end)
    both = section(trial, start, end)
    split = "        // RFC 9112 §3.2."
    left, right = [body.index(split) for body in (base, both)]
    parsers = {"Base": base, "MethodOnly": both[:right] + base[left:],
               "TargetOnly": base[:left] + both[right:], "Both": both}
    path.write_text("using System.Buffers;\nusing System.Text;\nsealed partial class Wire {\n" +
                    shared + "".join(body.replace("ParseRequestLine(", name + "(")
                                     for name, body in parsers.items()) + "}\n")
    for name in ["StartLine", "VersionTable.g"]:
        (work / f"{name}.cs").write_text(source(name))
    (work / "Probe.cs").write_text((HERE / "Probe.cs").read_text())
    (work / "Probe.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
    <NuGetAudit>false</NuGetAudit>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
  </PropertyGroup>
</Project>""")
    subprocess.run(["dotnet", "build", "-c", "Release", "-p:UseSharedCompilation=false"],
                   cwd=work, stdout=sys.stderr, check=True)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        build(Path(tmp))
        subprocess.run(["dotnet", "bin/Release/net11.0/Probe.dll"], cwd=tmp, check=True,
                       env=dict(os.environ, DOTNET_TieredCompilation="0"))
