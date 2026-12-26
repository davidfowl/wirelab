"""Add memory checkpoints to a disposable copy of the existing C# client benchmark."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


VARIANTS = ("before", "defaults", "fields", "both")


def replace_one(source, marker, replacement):
    if source.count(marker) != 1:
        raise ValueError(f"Expected one occurrence of {marker!r}")
    return source.replace(marker, replacement)


def inject(program):
    # Keep both send loops, reply checks and warmup/count calls verbatim.
    start = "int size = name switch"
    for marker, replacement in (
        (start, '''if (kind is not ("empty" or "wirelab" or "httpclient") || name != "small" || warm < 0 || count < 0)
    throw new ArgumentException("Expected {empty|wirelab|httpclient} PORT small WARM COUNT");
Probe.Pause("start");
if (kind == "empty")
{
    Probe.Pause("warm");
    Probe.Finish(null);
    return;
}
''' + start),
        ('Console.WriteLine("ready");\nConsole.ReadLine();', 'Probe.Pause("warm");'),
        ('Console.WriteLine("done");\nConsole.ReadLine();', 'Probe.Finish(run);'),
    ):
        program = replace_one(program, marker, replacement)
    return program


def sites():
    constructor = "    internal Wire(Stream transport, CancellationToken token) : this(transport, token, new(), default) { }"
    shared = "    private static readonly Http11.ServerOptions ClientDefaults = new();\n"
    yield "Wire.cs", "defaults", constructor, shared + constructor.replace("new()", "ClientDefaults")
    marker = '        10 when Ascii.EqualsIgnoreCase(name, "user-agent"u8) => "user-agent",\n'
    extra = '        12 when Ascii.EqualsIgnoreCase(name, "content-type"u8) => "content-type",\n'
    yield "Server.cs", "fields", marker, marker + extra


def configure(src, variant):
    if variant not in VARIANTS:
        raise ValueError(variant)
    # Accept either checkout. Reconstruct the historical sites only inside
    # the disposable copy and require each edit to match exactly once.
    for name, key, old, new in sites():
        path = src / name
        text = path.read_text()
        if new in text:
            text = replace_one(text, new, old)
        path.write_text(replace_one(text, old, new if variant in (key, "both") else old))


def build(output, *, variant="before", plain=False, workstation=False):
    with TemporaryDirectory() as directory:
        work = Path(directory)
        for file in ("global.json", "Directory.Build.props"):
            shutil.copyfile(ROOT / file, work / file)
        for tree in ("src/csharp", "bench/clients/csharp"):
            shutil.copytree(ROOT / tree, work / tree, ignore=shutil.ignore_patterns("bin", "obj"))
        project = work / "bench/clients/csharp"
        configure(work / "src/csharp", variant)
        if not plain:
            program = project / "Program.cs"
            program.write_text(inject(program.read_text()))
            shutil.copyfile(HERE / "Probe.cs", project / "Probe.cs")
        cmd = ["dotnet", "build", project, "-c", "Release", "-o", output.resolve(),
               "-p:UseSharedCompilation=false"]
        if workstation:
            cmd.append("-p:ServerGarbageCollection=false")
        subprocess.run(cmd, cwd=work, check=True)
        config = json.loads((output / "Clients.runtimeconfig.json").read_text())
        if config["runtimeOptions"]["configProperties"]["System.GC.Server"] != (not workstation):
            raise ValueError("Unexpected GC mode")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--variant", choices=VARIANTS, default="before")
    parser.add_argument("--plain", action="store_true", help="keep the original benchmark protocol")
    parser.add_argument("--workstation", action="store_true", help="disable server GC")
    build(**vars(parser.parse_args()))
