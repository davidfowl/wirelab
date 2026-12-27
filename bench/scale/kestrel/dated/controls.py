"""Use the exact paired libraries in the pipeline and deterministic clock checks."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .build import HERE, ROOT, compile_project, digest


def prepare(work):
    dest = work / "controls"
    dest.mkdir(exist_ok=True)
    (dest / "Probe.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net11.0</TargetFramework>
<TreatWarningsAsErrors>true</TreatWarningsAsErrors><NuGetAudit>false</NuGetAudit>
<TieredCompilation>false</TieredCompilation><ServerGarbageCollection>true</ServerGarbageCollection>
<Nullable>enable</Nullable><ImplicitUsings>enable</ImplicitUsings></PropertyGroup>
<ItemGroup><Reference Include="Http11"><HintPath>../stock/Http11.dll</HintPath></Reference></ItemGroup>
</Project>""")
    shutil.copy(HERE / "Probe.cs.in", dest / "Program.cs")
    shutil.copy(ROOT / "bench/csharp/Exchange.cs", dest)
    code = (ROOT / "bench/dotnet/status_prefix/Check.cs.in").read_text()
    (dest / "Checks.cs").write_text(code + "\n" + (ROOT / "bench/dotnet/date/Check.cs.in").read_text())
    compile_project(dest, work / "probe")


def check(work):
    prepare(work)
    for name in ("stock", "shared", "pause", "reread", "rollback"):
        library = work / name / "Http11.dll"
        clone = shutil.copy(library, work / "probe")
        if digest(Path(clone)) != digest(library):
            raise ValueError("library changed")
        mode = "pause" if name == "reread" else name
        run = subprocess.run(["dotnet", work / "probe/Probe.dll", mode], cwd=work,
                             env=dict(os.environ, WIRELAB_DATE_CHECK="1"), capture_output=True,
                             text=True, timeout=90)
        error = {"reread": "Wrong publication", "rollback": "Wrong rollback"}.get(name)
        if ("Verified 800 connections" not in run.stdout or
                (error and (run.returncode != 2 or run.stderr.strip() != error)) or
                (not error and run.returncode) or
                (name in ("pause", "shared") and "16384 simultaneous-worker" not in run.stdout) or
                (name == "pause" and "Verified both publication orders" not in run.stdout)):
            raise ValueError((name, run.returncode, run.stdout, run.stderr[-500:]))
        print(name, digest(library), run.stdout.strip(), run.stderr.strip(), flush=True)
        if name in ("stock", "shared"):
            read = subprocess.run(["dotnet", work / "reader/Reader.dll", library], cwd=work,
                                  capture_output=True, text=True, timeout=60)
            if name == "stock":
                if read.returncode or not read.stdout.rstrip().endswith("end WriterBytes"):
                    raise ValueError("baseline writer extraction failed")
            elif not read.returncode or "InvalidDataException: Start" not in read.stderr:
                raise ValueError("check writer proof boundary")
            print(name, "extracted" if not read.returncode else "Start outside proof", flush=True)
    shutil.copy(work / "shared/Http11.dll", work / "probe")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
