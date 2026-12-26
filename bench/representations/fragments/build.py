"""Compare identical public endpoint declarations before and after preparing field lines."""
import argparse
from functools import partial
from pathlib import Path
import subprocess

from bench.representations.once.selected import edit
from bench.representations.paths.build import build
from bench.representations.specialize.alloc import instrument
from bench.representations.specialize.build import prepare

TEXT = "café"
LARGE = "z" * 8193


def routes(work):
    cs = work / "examples/csharp/Program.cs"
    bl = work / "examples/blood/main.blood"
    rs = work / "src/rattle/examples/hello.rs"
    edit(bl, "enum Route { Hello,", "enum Route { Hello, Unicode, Empty, Large,")
    for route, text in [("Unicode", TEXT), ("Empty", ""), ("Large", LARGE)]:
        marker = "if app is .Hello"
        edit(bl, marker, f'if app is .{route} {{ return .Some("{text}") }}\n        ' + marker)
        marker = ".Hello => { res.status = 500; return },"
        edit(bl, marker, marker + f"\n            .{route} => {{ res.status = 500; return }},")
    for method in ["GET", "HEAD"]:
        for path, route, text in [("/", "Hello", "Hello World!"), ("/unicode", "Unicode", TEXT),
                                  ("/empty", "Empty", ""), ("/large", "Large", LARGE)]:
            if path == "/" and method == "GET":
                continue
            marker = '    Endpoint.Borrowed("POST", "/echo"'
            edit(cs, marker, f'    Endpoint.FixedText("{method}", "{path}", "{text}", maxBodyBytes: 0),\n' + marker)
            marker = '        .repeated("POST", "/echo"'
            edit(rs, marker, f'        .fixed_text("{method}", "{path}", "{text}", 0, None)?\n' + marker)
            marker = '            wire.Endpoint<Route> { method: "POST", path: "/echo"'
            edit(bl, marker, f'            wire.Endpoint<Route> {{ method: "{method}", path: "{path}", '
                 f'handler: .{route}, max_body_bytes: 0 }},\n' + marker)


def configure(work, trial, *, meter):
    if trial:
        for language in ("csharp", "blood", "rattle"):
            patch = Path(__file__).resolve().parent / language / "trial.patch"
            subprocess.run(["git", "apply", patch], cwd=work, check=True)
    (instrument if meter else prepare)(work, True)
    routes(work)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--only", choices=["before", "after"])
    parser.add_argument("--native", action="store_true")
    args = parser.parse_args()
    for version in ("before", "after"):
        if args.only and version != args.only:
            continue
        for meter in ([False] if args.native else [False, True]):
            dest = args.dest / "meter" if meter else args.dest
            build(args.baseline.resolve(), dest / version, version == "after", args.native,
                  prepare=partial(configure, meter=meter))
