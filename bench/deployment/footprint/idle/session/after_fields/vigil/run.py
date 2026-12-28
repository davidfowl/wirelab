"""Record observed availability and responses. Let Vigil decide the properties."""
from hashlib import sha256
import json
from pathlib import Path
import re
import resource
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory

from .....first_fill.check import PROGRESS, build
from ..edit import PIN

HERE = Path(__file__).parent
MODEL = "vigil/models/response_credit.vigil"
MARK = re.compile(r"  ([a-z]+)\(([0-9]+)\) ([0-9]+)")


def digest(lib):
    return sha256(lib.read_bytes()).hexdigest()


def traces(name, lines):
    records = []
    for number, label in enumerate(("complete", "cancel"), 1):
        if next(lines) != label:
            raise ValueError("wrong schedule")
        marks = ["reading", "writing"] + (["cancelled"] if number == 2 else [])
        marks += ["during", "settling", "terminal", "returned", "after"]
        records += ["", f'trace "{name}, {label}"', f"  from scenario {number} seed 0"]
        if name == "early":
            records.append("  expect violates held_for_write" + (", cancel_holds" if number == 2 else ""))
        else:
            records.append("  expect holds")
        previous = -1
        for mark in marks:
            line = next(lines)
            match = MARK.fullmatch(line)
            if not match or match[1] != mark or int(match[3]) < previous:
                raise ValueError("missing or unordered observation")
            previous = int(match[3])
            records.append(line)
    if next(lines, None) is not None:
        raise ValueError("extra observations")
    return records


def capture(root, tree, output):
    # Keep all builds and transport output outside the source tree.
    inputs = {key: root / arm / "jit/Http11.dll" for key, arm in
              (("stock", "stock"), ("step", "scratch"))}
    with (root / "trials.jsonl").open() as file:
        pins = json.loads(next(file))
    if any(pins[str(lib.relative_to(root))] != digest(lib) for lib in inputs.values()):
        raise ValueError("unexpected compiler inputs")
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", PROGRESS, "tests/library/csharp/TestConnection.cs"])
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    # Deliberately release the grant just before the final response.
    path = tree / "src/csharp/Server.cs"
    text = path.read_text()
    key = "                if (LastReply(close || allowed,"
    if text.count(key) != 1:
        raise ValueError("review control site")
    path.write_text(text.replace(key, """                reservation.Release(null);
                reservation = default;
""" + key))
    project = tree / PROGRESS
    copyfile(HERE / "Peer.cs", project / "Program.cs")
    copyfile(tree / "tests/library/csharp/TestConnection.cs", project / "TestConnection.cs")
    host = tree / "out"
    build(project, host)
    lib = host / "Http11.dll"
    rows = ["-- Linux .NET 11. Relative monotonic nanoseconds. See after_fields/vigil/run.py."]
    for name in ("early", "stock", "step"):
        if name != "early":
            copyfile(inputs[name], lib)
        rows.append(f"-- {name} Http11.dll sha256 {digest(lib)}")
        values = subprocess.check_output(["dotnet", host / "Progress.dll"], timeout=30, text=True)
        rows.extend(traces(name, iter(values.splitlines())))
        rows.append("")
    recorded = tree / "marks.trace"
    recorded.write_text("\n".join(rows))
    subprocess.run(["vigil/bin/vigil", "judge", MODEL, recorded, "--unit", "ns"], check=True)
    with output.open("x") as stream:
        stream.write(recorded.read_text())


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with TemporaryDirectory() as tmp:
        capture(Path(sys.argv[1]).resolve(), Path(tmp), Path(sys.argv[2]))
