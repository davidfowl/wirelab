"""Check matching worker, slot and socket on each call to the lifted Serve."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ...run import PROJECT, ROOT, instrument
from ..variants import configure

HERE = Path(__file__).parent


def build(work):
    source = work / "src/csharp"
    shutil.copy(ROOT / "global.json", work)
    shutil.copytree(ROOT / "src/csharp", source, ignore=shutil.ignore_patterns("bin", "obj"))
    configure(source, "lift", False)
    shutil.copy(HERE / "Identity.cs.in", source / "Http11/Identity.cs")
    instrument(source / "Server.cs", [
        ("var slot = idle.Add(index);", "var slot = idle.Add(index); Identity.Register(index, slot);"),
        ("try { await Serve(accepted, index, slot); }", """Identity.Accept(index, accepted);
                try
                {
                    if (Identity.Alter(index))
                        await Serve(accepted, Identity.Index(index), Identity.Slot(index, slot));
                    else
                        await Serve(accepted, index, slot);
                }"""),
        ("using var socket = accepted;", """using var socket = accepted;
                if (!await Identity.Enter(accepted, index, slot)) return;"""),
        ("idle.Release(slot);", "Identity.Release(index, slot, accepted); idle.Release(slot);"),
    ])
    app = work / "check"
    app.mkdir()
    reference = '<ItemGroup><ProjectReference Include="../src/csharp/Http11/Http11.csproj" /></ItemGroup>'
    (app / "Check.csproj").write_text(PROJECT.format(output="Exe", reference=reference))
    shutil.copy(HERE / "Program.cs.in", app / "Program.cs")
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=180)
    return app / "bin/Release/net11.0/Check.dll"


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        binary = build(Path(tmp))
        for mode in ("normal", "index", "slot", "pair"):
            subprocess.run(["dotnet", binary, mode], timeout=60, check=True)
