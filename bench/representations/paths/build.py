"""Build equal handlers that use X-Trace only for echo, in disposable trees."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.once.selected import edit


def configure(work, paths):
    cs = work / "examples/csharp/Program.cs"
    blood = work / "examples/blood/main.blood"
    rust = work / "src/rattle/examples/hello.rs"
    edit(cs, "HeaderProjection.None",
         'HeaderProjection.None.ForPath("/echo", HeaderProjection.Select("X-Trace"))'
         if paths else 'HeaderProjection.Select("X-Trace")')
    edit(blood, "wire.project(App {}, .None)",
         'wire.project_paths(App {}, [wire.PathHeader { path: "/echo", header: "X-Trace" }])'
         if paths else 'wire.project(App {}, .Some("X-Trace"))')
    edit(rust, "HeaderSelection::none()",
         'HeaderSelection::none().for_path("/echo", &["X-Trace"])?'
         if paths else 'HeaderSelection::new(&["X-Trace"])?')
    marker = "    var response = new HttpResponse(200, request.Body);"
    edit(cs, marker, '''    int seen = 0;
    foreach (var value in request.Values("X-Trace")) {
        if (value != (seen == 0 ? "one" : "two")) return new HttpResponse(400);
        seen++;
    }
    if (seen != 2) return new HttpResponse(400);
''' + marker)
    marker = "            res.body.push_bytes(req.body)"
    edit(blood, marker, '''            if req.selected.len() != 2 ||
                !std.bytes.eq(req.selected.value(0), b"one") ||
                !std.bytes.eq(req.selected.value(1), b"two") {
                res.status = 400
                return
            }
''' + marker)
    # The native compiler requires taking a field across a private struct
    # boundary. Apply the example's ownership fix to the older copy too.
    if "fn handle(request: SelectedRequest" in rust.read_text():
        edit(rust, "fn handle(request: SelectedRequest", "fn handle(mut request: SelectedRequest")
        edit(rust, "Response::new(200, request.body)", "Response::new(200, std::mem::take(&mut request.body))")
    marker = "            let mut response = Response::new(200, std::mem::take(&mut request.body));"
    edit(rust, marker, '''            if !request.values("X-Trace").unwrap().eq([&b"one"[..], &b"two"[..]]) {
                return Response::new(400, Vec::new());
            }
''' + marker)


def build(root, dest, paths, native, *, prepare=configure):
    dest.mkdir(parents=True, exist_ok=True)
    # Keep the checkout's relative Rattle toolchain override.
    with TemporaryDirectory(dir=root.parent) as tmp:
        work = Path(tmp)
        (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
        shutil.copyfile(root / "global.json", work / "global.json")
        for tree in ("examples/csharp", "examples/blood", "src/csharp", "src/blood", "src/rattle"):
            shutil.copytree(root / tree, work / tree,
                            ignore=shutil.ignore_patterns("bin", "obj", ".blood", "hello", "wire", "bazel-*"))
        prepare(work, paths)
        if not native:
            subprocess.run(["bash", "bench/representations/once/build.sh", work, dest], check=True)
            return
        # A separate timing target in this disposable tree. No verifier verdict
        # for this executable. Keep the repository's proved targets intact.
        rattle = work / "src/rattle"
        with (rattle / "BUILD.bazel").open("a") as file:
            file.write("""
rattle_binary(
    name = "path_timing",
    proved = False,
    o3 = True,
    root = "examples/hello.rs",
    srcs = ["examples/hello.rs"],
    deps = ["@rattle//library/std", ":http11"],
)
""")
        cache = Path(os.environ["XDG_CACHE_HOME"]) / "bazel"
        subprocess.run(["bazel", f"--output_user_root={cache}", f"--output_base={cache}/paths",
                        "--batch", "build", ":path_timing"], cwd=rattle, check=True)
        shutil.copy(rattle / "bazel-bin/path_timing", dest / "native")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--native", action="store_true", help="build only native Rattle O3 without a proof verdict")
    args = parser.parse_args()
    # Always generate the pair together. Never default both builds to global selection.
    build(args.baseline.resolve(), args.dest / "before", False, args.native)
    build(Path.cwd(), args.dest / "after", True, args.native)


if __name__ == "__main__":
    main()
