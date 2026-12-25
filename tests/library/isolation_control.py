"""Check that the isolation probe catches a listener serving one extra client."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.interop import server
from tests.library.consumers import EXAMPLES
from tests.library.idle_slots import SLOTS
from tests.library.isolation import OverCapacity, capacity
from tests.server.admission.probe import ROOT, instrument


def build(work: Path, slots: int) -> Path:
    app = work / "examples/csharp"
    shutil.copy(ROOT / "global.json", work)
    for folder in (app, work / "src/csharp"):
        shutil.copytree(ROOT / folder.relative_to(work), folder,
                        ignore=shutil.ignore_patterns("bin", "obj"))
    instrument(app / "Program.cs", [
        ("Port = args.Length", f"MaxConnections = {slots},\n    Port = args.Length"),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=300)
    return app / "bin/Release/net11.0/Example.dll"


def main():
    if not __debug__:
        raise RuntimeError("run without -O")
    limit = SLOTS["csharp"]
    _, port = EXAMPLES["csharp"]
    with TemporaryDirectory() as work:
        app = build(Path(work).resolve(), limit + 1)
        with server(["dotnet", str(app), str(port)], port):
            try:
                capacity(("127.0.0.1", port), limit)
            except OverCapacity:
                print(f"csharp isolation caught service on connection {limit + 1}")
            else:
                raise AssertionError("isolation missed the extra slot")


if __name__ == "__main__":
    main()
