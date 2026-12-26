"""Require two ordered values among 30 unused fields, with the same handler decision."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from .run import CASES, compare

# The shipped hello app has no use for initial headers. Transform only copies
# of its handler to check the two values and refuse everything else.
def edit(path, marker, replacement):
    source = path.read_text()
    if source.count(marker) != 1:
        raise ValueError(f"Expected one {marker} in {path}")
    path.write_text(source.replace(marker, replacement))


def build(root, dest, projected):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
        shutil.copyfile(root / "global.json", work / "global.json")
        for lang in ("csharp", "blood"):
            for tree in ("examples", "src"):
                shutil.copytree(root / tree / lang, work / tree / lang,
                                ignore=shutil.ignore_patterns("bin", "obj", ".blood", "hello", "wire"))
        shutil.copytree(root / "src/rattle/src", work / "src/rattle/src")
        rust = work / "src/rattle/examples/hello.rs"
        rust.parent.mkdir()
        shutil.copyfile(root / "src/rattle/examples/hello.rs", rust)
        cs = work / "examples/csharp/Program.cs"
        blood = work / "examples/blood/main.blood"
        if projected:
            edit(cs, "HeaderProjection.None", 'HeaderProjection.Select("X-Trace")')
            edit(rust, "HeaderSelection::none()", 'HeaderSelection::new(&["X-Trace"])?')
            edit(blood, "wire.project(App {}, .None)", 'wire.project(App {}, .Some("X-Trace"))')
        select = ('foreach (var value in request.Values("X-Trace")) {'
                  if projected else '''foreach (var field in request.Headers) {
        if (field.Name != "x-trace") continue;
        var value = field.Value;''')
        marker = "    var response = (request.Method, request.Path) switch"
        edit(cs, marker, f'''    int seen = 0;
    {select}
        if (value != (seen == 0 ? "one" : "two")) return ValueTask.FromResult(new HttpResponse(400));
        seen++;
    }}
    if (seen != 2) return ValueTask.FromResult(new HttpResponse(400));
''' + marker)
        values = ('request.values("X-Trace").expect("registered at startup")' if projected else
                  'request.headers.iter().filter(|(k, _)| k == "x-trace").map(|(_, v)| v.as_slice())')
        marker = "    match (request.method.as_str(), request.path()) {"
        edit(rust, marker, f'''    if !{values}.eq([&b"one"[..], &b"two"[..]]) {{
        return Response::new(400, Vec::new());
    }}
''' + marker)
        fields = "req.selected" if projected else "req.headers"
        select = ("let value = req.selected.value(i)" if projected else
                  """let f = req.headers[i]
            if !std.bytes.eq(f.name.view_of(), b"x-trace") { continue }
            let value = f.value.view_of()""")
        marker = "        let method = req.method"
        edit(blood, marker, f'''        let seen: u64 = 0
        for i in 0..{fields}.len() {{
            {select}
            if !std.bytes.eq(value, if seen == 0 {{ b"one" }} else {{ b"two" }}) {{
                res.status = 400
                return
            }}
            seen += 1
        }}
        if seen != 2 {{ res.status = 400; return }}
''' + marker)
        subprocess.run(["bash", str(Path(__file__).with_name("build.sh")), work, dest],
                       check=True, stdout=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for label, root in [("before", args.baseline), ("after", Path.cwd())]:
        build(root, args.dest / label, label == "after")
    os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
    CASES["selected"] = (b"X-Extra: abcdefghijklmnop\r\n" * 15 + b"X-Trace: one\r\n") + (
        b"X-Extra: abcdefghijklmnop\r\n" * 15 + b"x-trace: two\r\n")
    compare(args.dest / "before", args.dest / "after", ["csharp", "blood", "rust"], ["selected"])


if __name__ == "__main__":
    main()
