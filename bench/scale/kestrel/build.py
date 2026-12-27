"""Build the original two stores and two disposable Kestrel application controls."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
BOUNDARY = ROOT / "comparison/boundary"


def application(source, variant):
    if variant == "terminal":
        marker = 'app.MapGet("/control/tails/{kind}"'
        if source.count(marker) != 1:
            raise ValueError("expected control route")
        return source[:source.index(marker)] + Path(__file__).with_name("Terminal.cs.in").read_text()
    if variant == "plain":
        start = source.index("    // Keep the validator fixed")
        stop = source.index("    return Results.Bytes(data, entityTag: tag);", start)
        if source[start:stop].count("SHA256.HashData(data)") != 1:
            raise ValueError("unexpected validator")
        return source[:start] + "    return Results.Bytes(data);" + source[source.index("\n", stop):]
    raise ValueError(variant)


def build(folder):
    folder.mkdir()
    for name in ("global.json", "Directory.Build.props"):
        shutil.copy(ROOT / name, folder)
    ignore = shutil.ignore_patterns("obj", "bin")
    shutil.copytree(ROOT / "src/csharp", folder / "src/csharp", ignore=ignore)
    for variant in ("wirelab", "original", "plain", "terminal"):
        name = "csharp" if variant == "wirelab" else "kestrel"
        host = folder / "comparison/boundary" / variant
        shutil.copytree(BOUNDARY / name, host, ignore=ignore)
        program = host / "Program.cs"
        if variant in ("plain", "terminal"):
            program.write_text(application(program.read_text(), variant))
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                        "-o", folder / variant], cwd=host, check=True)

    portable(folder)


def portable(folder):
    config = json.loads((folder / "wirelab/Store.runtimeconfig.json").read_text())
    config["runtimeOptions"]["configProperties"]["Http11.PortableSockets"] = True
    (folder / "portable.json").write_text(json.dumps(config))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
