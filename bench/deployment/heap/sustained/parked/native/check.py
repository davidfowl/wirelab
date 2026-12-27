"""Run the parked session schedules in disposable Native AOT executables."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..build import change
from .build import ARMS, extract, publish

TEMPLATE = Path(__file__).resolve().parents[1] / "Parked.cs.in"
GUARD = """if (System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeSupported ||
    System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeCompiled)
    throw new InvalidOperationException("Expected Native AOT");

"""


def probe(tree, name):
    extract(tree, "split" if name == "omit" else name)
    if name == "omit":
        # Only skip the prefetch after the permitted leading CRLF.
        server = tree / "src/csharp/Server.cs"
        line = "line = await RequestLine(true);"
        server.write_text(change(server.read_text(), "await Fill();\n                " + line, line))

    # Keep the pinned project's relative reference to the same Http11 sources.
    source = tree / "tests/library/csharp"
    app = source.with_name("probe")
    app.mkdir()
    shutil.copy(source / "Checks.csproj", app / "Probe.csproj")
    for helper in ("ManualClock.cs", "ScriptedStream.cs"):
        (app / helper).write_text("#nullable enable\n" + (source / helper).read_text())
    program = TEMPLATE.read_text()
    if program.count("await Check(") != 13:
        raise ValueError("review parked schedules")
    anchor = "const string Get ="
    (app / "Parked.cs").write_text(change(program, anchor, GUARD + anchor))
    publish(app, tree / "native")
    return tree / "native/Probe"


def check(work):
    work.mkdir(parents=True, exist_ok=True)
    for name in (*ARMS, "omit"):
        with TemporaryDirectory(dir=work, prefix=name) as folder:
            executable = probe(Path(folder), name)
            result = subprocess.run([executable], stdout=subprocess.PIPE, text=True, timeout=15)
        expected = ["blank EOF status=400 calls=0 Rejected=1"] if name == "omit" else []
        if result.returncode != int(name == "omit") or result.stdout.splitlines() != expected:
            raise ValueError(f"{name} returned {result.returncode}: {result.stdout}")
        print(name, "caught missing refill" if expected else "13 Native AOT schedules passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    check(parser.parse_args().work.resolve())
