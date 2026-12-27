"""Build a private host around the same library and six-body selector."""
from pathlib import Path
import subprocess
import sys

from ...dated.build import ROOT, change, compile_project, digest

PIN = "c49d9c92d2ea5cc9d4da21d07efb349ea82642e9"
HERE = Path(__file__).resolve().parent


def build(work):
    tree = work / "tree"
    tree.mkdir(parents=True)
    paths = ["src/csharp", "global.json", "Directory.Build.props", "bench/paired/Paired.csproj"]
    data = subprocess.check_output(["git", "archive", PIN, *paths], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=data, check=True)
    project = tree / "bench/paired"
    src = (HERE.parent / "Program.cs.in").read_text()
    src = change(src, "Response Reply(", """int size = int.Parse(args[2]);
if (size == 65536)
{
    for (int i = 0; i < bodies.Length; ++i)
    {
        var bytes = new byte[size];
        for (int j = 0; j < size; ++j) bytes[j] = (byte)j;
        bodies[i].CopyTo(bytes, 0);
        bodies[i] = bytes;
    }
}
else if (size != 3) throw new ArgumentException();

// Eager construction on one thread. The six responses and arrays
// remain private and unchanged until the listener exits.
Response[]? cache = mode is "cache" or "alias"
    ? bodies.Select(bytes => new Response(200, bytes)).ToArray() : null;

Response Reply(""")
    src = change(src, "? new Response(200, bodies[pick.Code]) : new Response(404);",
                 """? cache is null ? new Response(200, bodies[pick.Code])
            : cache[mode == "alias" && pick.Code == 4 ? 3 : pick.Code]
        : new Response(404);""")
    src = change(src, '"borrow" or "first" or "neighbor"', '"borrow" or "cache" or "alias"')
    (project / "Program.cs").write_text(src)
    compile_project(project, work / "stock")
    for path in (project / "Program.cs", work / "stock/Http11.dll", work / "stock/Paired.dll"):
        print(path.name, digest(path))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
