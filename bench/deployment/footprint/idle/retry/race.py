"""Replay the clearLate counterexample from IdleRetry.tla on loopback."""
from pathlib import Path
import resource
from shutil import copyfile
import subprocess
from tempfile import TemporaryDirectory

from ...first_fill.check import PROGRESS, build
from .edit import PIN, edit, replace
from .trace import HERE, MARK


def run(tree, fault, candidate):
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", PROGRESS])
    tree.mkdir()
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    candidate(tree)
    # The barrier is identical in both builds. Only the control consumes
    # the newly arrived readiness bit without another receive.
    drop = "Consume();" if fault else ""
    replace(tree / "src/csharp/SocketWatch.cs",
            "if (!Try(out count, out var error)) return false;", """if (!Try(out count, out var error))
                {
                    (AppContext.GetData("Retry.OnMiss") as Action)?.Invoke();
                    """ + drop + """
                    return false;
                }""")
    copyfile(HERE / "Report.cs", tree / PROGRESS / "Program.cs")
    build(tree / PROGRESS, tree / "host")
    case = "clearLate" if fault else "race"
    expected = [("parked", 0), ("report", 1)]
    if fault:
        expected.append(("stranded", len(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")))
    expected.append(("outcome", 200))
    for _ in range(8):
        data = subprocess.check_output(["dotnet", tree / "host/Progress.dll", case], timeout=15, text=True)
        for line, (name, value) in zip(data.splitlines(), expected, strict=True):
            match = MARK.fullmatch(line)
            if not match or match[1] != name or int(match[2]) != value:
                raise ValueError("unexpected event")
    print(case, "8 launches", expected, flush=True)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    import sys
    if sys.argv[1:] == ["reload"]:
        from .reload.edit import edit
    elif sys.argv[1:]:
        raise ValueError("expected reload or no argument")
    with TemporaryDirectory() as directory:
        for fault in (False, True):
            run(Path(directory) / str(fault), fault, edit)
