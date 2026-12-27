"""Use the same pinned stock, timing host and inputs for the combined build."""
from contextlib import redirect_stdout
from pathlib import Path
import shutil
import subprocess
import sys

from bench.csharp.buffered_head import control
from bench.csharp.buffered_head.direct import BEFORE, DIRECT
from bench.csharp.fields.neighbor.build import ARMS, change, compile_project, digest, edit, ROOT

PIN = "426c7185aabea4777dbeea4a5cd1175fa2e5b356"
FIXTURE = "bench/csharp/fields/neighbor"


def sources(server, probe, arm):
    if arm != "stock":
        server = change(server, BEFORE, DIRECT)
    return edit(server, probe, arm)


def build(work, checker):
    tree = work / "tree"
    tree.mkdir(parents=True)
    paths = ["src/csharp", "global.json", "Directory.Build.props", FIXTURE,
             "bench/csharp/Exchange.cs", "bench/csharp/buffered_head/cost",
             "tests/library/csharp/TestConnection.cs"]
    archive = subprocess.check_output(["git", "archive", PIN, *paths], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    server = tree / "src/csharp/Server.cs"
    lib = server.parent / "Http11"
    original = server.read_text()
    probe = (tree / FIXTURE / "Collect.cs.in").read_text()
    pins = []
    for arm in ARMS:
        text, helper = sources(original, probe, arm)
        server.write_text(text)
        (lib / "Collect.cs").write_text(helper)
        target = work / arm
        compile_project(lib, target)
        pins.append(f"{arm} {digest(server)} {digest(target / 'Http11.dll')}")
        if arm != "length":
            (target / "check").mkdir()
            for suffix in (".dll", ".deps.json", ".runtimeconfig.json"):
                shutil.copy(checker / ("AllocationProbe" + suffix), target / "check")
            shutil.copy(target / "Http11.dll", target / "check")
    (work / "builds.txt").write_text("\n".join(pins) + "\n")
    with (work / "split.jsonl").open("x") as out, redirect_stdout(out):
        control.controls(work, ARMS[:2])


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
