"""Show that the two-editor test catches a PUT that ignores a stale ETag."""
from ast import literal_eval
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from . import check
else:
    import check


def build(root, *, altered):
    for path in ("src/csharp", "examples/apps/csharp"):
        shutil.copytree(check.ROOT / path, root / path, ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(check.ROOT / "global.json", root)
    project = root / "examples/apps/csharp"
    if altered:
        # Keep create-only PUT, missing tasks and conditional DELETE intact.
        board = project / "TaskBoard.cs"
        source = board.read_text()
        guard = "else if (guard.Value != entry?.Tag) return new(412);"
        if source.count(guard) != 1:
            raise ValueError("Expected one If-Match check in TaskBoard.cs")
        board.write_text(source.replace(guard,
            'else if (entry == null || (request.Method != "PUT" && guard.Value != entry.Tag)) return new(412);'))

    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"],
                   cwd=project, check=True, timeout=180)
    return ["dotnet", project / "bin/Release/net11.0/Apps.dll"]


def experiment(root):
    with check.host(build(root / "original", altered=False)) as port:
        check.board(port)
    print("Original board accepted one save and rejected the stale one.", flush=True)

    with check.host(build(root / "altered", altered=True)) as port:
        try:
            check.board(port)
        except AssertionError as error:
            prefix = "lost update: "
            if not str(error).startswith(prefix):
                raise
            updates = literal_eval(str(error).removeprefix(prefix))
            if [status for status, _, _ in updates] != [204, 204]:
                raise
            print(f"Altered board accepted both saves. The test caught the {error}")
        else:
            raise RuntimeError("The two-editor test missed the removed PUT condition")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions to run the task board control")
    with tempfile.TemporaryDirectory() as directory:
        experiment(Path(directory))
