"""Build a private copy of the benchmark with clock access only at dispatch."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

HOST = Path("bench/blood/profile/copy/blood")
LIB = Path("src/blood")
FIELDS = ("calls", "outside", "enter", "inner", "finish")


def replace(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise ValueError(f"unexpected dispatch source in {path.name}")
    path.write_text(text.replace(old, new))


def instrument(root, sentinel=False):
    for package in (HOST, LIB):
        (root / package).mkdir(parents=True)
        for source in package.glob("[!.]*.blood"):
            shutil.copyfile(source, root / source)
    (root / "workspace.blood").write_text(f'Workspace {{ members: ["{LIB}", "{HOST}"] }}\n')
    if sentinel:
        replace(root / HOST / "main.blood",
                "app.ready.with { visible => fill(app.data.view_of(), visible, mut res) }",
                "app.ready.with { _visible => fill(app.data.view_of(), false, mut res) }")
        return
    app = root / LIB / "application.blood"
    replace(app, "pub trait Handler {", """pub trait Handler {
    fn observed(app: Self, req: Request, selection: Option<HeaderSelection>, mut res: Response, _now: () -> u64) {
        Handler.handle_selected(app, req, selection, mut res)
    }""")
    call = "Handler.handle_shared(app, req.request, chosen, mut res)"
    replace(app, call, "\n                Handler.observed(app, req.request, chosen, mut res) { std.sys.Clock.now() }\n                .None\n            ")
    main = root / HOST / "main.blood"
    fields = "".join(f"\n    {k}: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0)," for k in FIELDS)
    replace(main, "struct Reply {", "struct Reply {" + fields)
    impl = "impl wire.Handler for Reply {"
    replace(main, impl, impl + "\n" + Path(__file__).with_name("observed.blood.in").read_text())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sentinel", action="store_true", help="mark inside copies instead of timing")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        instrument(root, options.sentinel)
        for args in (["check"], ["build", "-o", options.output.resolve()]):
            subprocess.run(["blood", *args], cwd=root / HOST, check=True)
