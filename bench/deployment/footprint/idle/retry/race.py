"""Replay the clearLate counterexample from IdleRetry.tla on loopback."""
import argparse
from pathlib import Path
import resource
from shutil import copyfile
import subprocess
from tempfile import TemporaryDirectory

from ...first_fill.check import PROGRESS, build
from .edit import PIN, edit, replace
from .common.edit import edit as common
from .reload.edit import edit as reload_stream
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
    size = len(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
    expected = [("parked", 0), ("report", 1), ("queued", size)]
    if fault:
        expected.extend([("stranded", size), ("rescue", 1)])
    expected.extend([("outcome", 200), ("answered", 1)])
    traces = []
    for launch in range(1, 9):
        data = subprocess.check_output(["dotnet", tree / "host/Progress.dll", case], timeout=15, text=True)
        previous = -1
        for line, (name, value) in zip(data.splitlines(), expected, strict=True):
            match = MARK.fullmatch(line)
            if not match or match[1] != name or int(match[2]) != value or int(match[3]) <= previous:
                raise ValueError("missing, unexpected or reordered event")
            previous = int(match[3])
        traces.extend([f'trace "{case} {launch}"', f'  from scenario {2 if fault else 1} seed 0',
                       '  expect violates unaided' if fault else '  expect holds', data])
    print(case, "8 launches", expected, flush=True)
    return traces


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    candidates = {"retry": edit, "reload": reload_stream, "common": common}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", nargs="?", choices=candidates, default="retry")
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        traces = [f"-- Instrumented {args.variant} and clearLate on Linux loopback. Monotonic ns per process.", ""]
        for fault in (False, True):
            traces.extend(run(Path(directory) / str(fault), fault, candidates[args.variant]))
        path = Path(directory) / "race.trace"
        path.write_text("\n".join(traces))
        subprocess.run(["vigil/bin/vigil", "judge", "vigil/models/idle_race.vigil", path,
                        "--unit", "ns"], check=True)
        if args.trace:
            with args.trace.open("x") as output:
                output.write(path.read_text())
