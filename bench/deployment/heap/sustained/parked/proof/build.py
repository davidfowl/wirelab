"""Compile the measured listener and one deliberate edit per control."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..build import change
from ..native.build import extract

RETRY = "line = await RequestLine(true);"
FILTER = "catch (EndOfStreamException ex) when (!committed)"
CONTROLS = {
    "omit": ("await Fill();\n                " + RETRY, RETRY),
    "branch": ("if (line.IsEmpty)", "if (!line.IsEmpty)"),
    "commit": ("bool committed = false;", "bool committed = used > 1;"),
    "filter": (FILTER, FILTER.replace("!committed", "committed")),
    # The null-forgiving annotation emits no instructions. Only the
    # polarity of the branch changes. Exercise a non-null result.
    "resume": ("if (!next.HasValue) return;\n            used = next.Value;",
               "if (next.HasValue) return;\n            used = next!.Value;"),
}
BUILDS = ("stock", "split", *CONTROLS)


def compile_one(work, name):
    output = work / name
    output.mkdir()
    with TemporaryDirectory(dir=work) as tmp:
        folder = Path(tmp)
        extract(folder, "stock" if name == "stock" else "split")
        app = folder / "src/csharp"
        if name in CONTROLS:
            server = app / "Server.cs"
            server.write_text(change(server.read_text(), *CONTROLS[name]))

        def build(project, target):
            subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                            "-v:q", "-o", target], cwd=project, check=True, timeout=240)

        build(app, output)
        if name not in CONTROLS:
            build(app / "Http11", output / "library")
    print("built", name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    work = parser.parse_args().work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda name: compile_one(work, name), BUILDS))
