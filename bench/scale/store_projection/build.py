"""Build private stores and two checked request shapes from the same pinned tree."""
import subprocess
import sys
from pathlib import Path

from ..copy_path import build as scale
from ..kestrel.dated.build import ROOT, change, compile_project, digest

PIN = "5dd2285d205e32dd1e9bd17636c1f04a07daf55d"
STORE = Path("comparison/boundary/csharp")
MODES = ("stock", "project", "neighbor")


def select(original, mode):
    if mode == "stock":
        return original
    field = {"project": "if-none-match", "neighbor": "x-if-none-match"}[mode]
    source = change(original, "HttpServer.ListenAsync(options,",
                    f'HttpServer.ListenProjectedAsync(options, HeaderProjection.Select("{field}"),')
    source = change(source, "request.Headers.Any", "request.SelectedHeaders.Any")
    if source.count("HttpRequest request") != 3:
        raise ValueError("store handlers changed")
    return source.replace("HttpRequest request", "ProjectedRequest request")


def wide(source):
    return change(source, 'idle := make(chan *conn, connections)', r'''lines := string(request[:len(request)-2])
    for i := 0; i < 49; i++ {
        lines += fmt.Sprintf("X-Field-%02d: value\r\n", i)
    }
    request = []byte(lines + "\r\n")
    idle := make(chan *conn, connections)''')


def build(work):
    work.mkdir()
    tree = work / "tree"
    tree.mkdir()
    data = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                    "src/csharp", STORE, "bench/scale/main.go"], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=data, check=True)
    app = tree / STORE
    program = app / "Program.cs"
    original = program.read_text()
    for mode in MODES:
        program.write_text(select(original, mode))
        compile_project(app, work / mode)
        print(mode, digest(program), digest(work / mode / "Store.dll"), flush=True)
    program.write_text(original)
    if scale.DRIVER.read_bytes() != (tree / "bench/scale/main.go").read_bytes():
        raise ValueError("scale driver changed")
    scale.build(work / "normal")
    dest = work / "wide"
    dest.mkdir()
    code = dest / "main.go"
    code.write_text(wide((work / "normal/main.go").read_text()))
    subprocess.run(["go", "build", "-trimpath", "-o", dest / "client", code], check=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
