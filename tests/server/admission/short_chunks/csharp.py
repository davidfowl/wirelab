"""Change only disposable copies. The control returns one byte just before dispatch."""
from pathlib import Path
import shutil
import subprocess

from tests.server.admission.probe import ROOT, instrument


def build(work: Path, refund: bool) -> list[str]:
    work = work.resolve()
    app = work / "tests/library/csharp"
    library = work / "src/csharp"
    shutil.copy(ROOT / "global.json", work)
    for folder in (app, library):
        shutil.copytree(ROOT / folder.relative_to(work), folder, ignore=shutil.ignore_patterns("bin", "obj"))
    instrument(app / "Program.cs", [("MaxBodyBytes = 3, MaxBufferedBodyBytes = 4",
                                     "MaxBodyBytes = 4, MaxBufferedBodyBytes = 4")])

    def compile_at(project):
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q",
                        f"-p:PathMap={work}=/src"], cwd=project, check=True, timeout=240)
        return project / "bin/Release/net11.0"

    # Keep the exact same consumer. Only swap the runtime library.
    output = compile_at(app)
    if refund:
        release = "internal void Release(Task? pending)"
        instrument(library / "ServerApplication.cs", [(release, """internal Reservation Shrink()
        {
            budget!.Return(1);
            return new Reservation(budget, bytes - 1);
        }

        """ + release)])
        respond = "if (!await app.RespondAsync(this, head, headers, stage, trailers, timeout)) return;"
        instrument(library / "Server.cs", [(respond, """if (mode == Mode.Chunks && stage?.Length == 3 && options.MaxBodyBytes == 4)
                    reservation = reservation.Shrink();
                """ + respond)])
        altered = compile_at(library / "Http11")
        shutil.copyfile(altered / "Http11.dll", output / "Http11.dll")
    return ["dotnet", str(output / "Checks.dll")]
