"""Build the same field probe with stock, adjacent-name and length-only readers."""
from pathlib import Path
import subprocess
import sys

from bench.scale.kestrel.dated.build import ROOT, change, compile_project, digest

HERE = Path(__file__).resolve().parent
PIN = "c7dee9d9f6b0960f7cd9e6eb39ea5c85b1d28c68"
ARMS = ("stock", "neighbor", "length")


def edit(src, probe, arm):
    if arm == "stock":
        return src, probe
    if arm not in ARMS:
        raise ValueError("arm")
    match = "Ascii.EqualsIgnoreCase(name, previous.AsSpan())" if arm == "neighbor" else "name.Length == previous.Length"
    src = change(src, "Field(HeaderProjection? projection, out bool selected, ReadOnlySpan<byte> s)",
                 "Field(HeaderProjection? projection, out bool selected, ReadOnlySpan<byte> s, string? previous = null)")
    src = change(src, "if (projection == null) key ??= FieldName(name);",
                 f"""if (projection == null)
            key ??= previous != null && {match}
                ? previous : FieldName(name);""")
    src = change(src, "public void Add(HttpField field)", """public readonly string? Previous =>
            count == 0 ? null : count == 1 ? first.Name : more![count - 2].Name;

        public void Add(HttpField field)""")
    src = change(src, "Field(projection, out bool selected, raw.Span)",
                 "Field(projection, out bool selected, raw.Span, fields.Previous)")
    return src, change(probe, "Field(null, out _, line.Span)", "Field(null, out _, line.Span, fields.Previous)")


def build(work):
    tree = work / "tree"
    tree.mkdir(parents=True)
    paths = ["src/csharp", "global.json", "Directory.Build.props",
             "bench/csharp/Exchange.cs", "bench/csharp/buffered_head/cost"]
    archive = subprocess.check_output(["git", "archive", PIN, *paths], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    src = tree / "src/csharp/Server.cs"
    lib = src.parent / "Http11"
    original = src.read_text()
    pins = []
    for arm in ARMS:
        text, probe = edit(original, (HERE / "Collect.cs.in").read_text(), arm)
        src.write_text(text)
        (lib / "Collect.cs").write_text(probe)
        compile_project(lib, work / arm)
        pins.append(f"{arm} {digest(src)} {digest(work / arm / 'Http11.dll')}")
    (work / "builds.txt").write_text("\n".join(pins) + "\n")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
