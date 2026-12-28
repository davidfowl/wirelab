"""Check public ServeConnectionAsync behavior in three clean Release builds."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..edit import PIN, edit


def alter(root):
    for file, before, after in (
        ("Wire.cs", "if (allowIdleEof && !active)", "if (allowIdleEof)"),
        ("Server.cs", "                    await Fill();\n                    line = await RequestLine(true);",
         """                    await FillCore(allowIdleEof: true);
                    if (end == 0) return;
                    line = await RequestLine(true);"""),
    ):
        path = root / "src/csharp" / file
        source = path.read_text()
        if source.count(before) != 1:
            raise ValueError(f"review {file} mutation")
        path.write_text(source.replace(before, after))


def main():
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", "tests/library/csharp/ScriptedStream.cs"])
    for arm in ("stock", "idle", "altered"):
        with TemporaryDirectory() as directory:
            tree = Path(directory)
            subprocess.run(["tar", "-x"], cwd=tree, input=archive, check=True)
            if arm != "stock":
                edit(tree)
            if arm == "altered":
                alter(tree)
            project = tree / Path(__file__).resolve().parent.relative_to(Path.cwd())
            project.mkdir(parents=True)
            for name in ("Program.cs", "Checks.csproj"):
                shutil.copy(Path(__file__).with_name(name), project)
            subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                           cwd=project, check=True)
            result = subprocess.run(["dotnet", "bin/Release/net11.0/Checks.dll"], cwd=project,
                                    capture_output=True, text=True, timeout=30)
            if arm == "altered" and result.returncode == 42 and result.stderr.splitlines() == [
                f"{case}, split={split}: {difference}"
                for split in (False, True) for case in ("blank", "blank reuse")
                for difference in ("Rejected expected 0, got 1", "TransportFailed expected 1, got 0")
            ]:
                print("altered: blank retry wrongly counted as Rejected")
                continue
            if result.returncode or arm == "altered":
                raise ValueError(f"{arm}: unexpected result {result.stdout} {result.stderr}")
            print(f"{arm}: {result.stdout.strip()}")


if __name__ == "__main__":
    main()
