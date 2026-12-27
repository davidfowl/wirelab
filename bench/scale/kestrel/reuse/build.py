"""Build the two library variants and same-length stale-value controls outside the tree."""
from pathlib import Path
import shutil
import subprocess
import sys

from ..dated.build import ROOT, FILES, change, compile_project, digest

PIN = "7e4c049431d6a4c62fafa9c4ed5799b1bad4c74a"
HERE = Path(__file__).resolve().parent


def source(original, variant):
    if variant == "stock":
        return original
    if variant not in ("shared", "target", "host"):
        raise ValueError(variant)
    entry = "    static (string Method, string Target, int Error) ParseRequestLine(ReadOnlySpan<byte> line)"
    helper = """    string? previousTarget, previousHost;

    static string Owned(ReadOnlySpan<byte> bytes, ref string? prior, Encoding encoding)
    {
        if (prior != null && Ascii.Equals(bytes, prior.AsSpan())) return prior;
        string text = encoding.GetString(bytes);
        prior = bytes.Length <= 64 ? text : null;
        return text;
    }

"""
    text = change(original, entry, helper + entry.replace("static ", ""))
    text = change(text, 'target.SequenceEqual("/"u8) ? "/" : Encoding.ASCII.GetString(target)',
                  'target.SequenceEqual("/"u8) ? (previousTarget = "/") : Owned(target, ref previousTarget, Encoding.ASCII)')
    text = change(text, 'Field(null, out _, s);', 'Field(null, out _, s, null);')
    text = change(text, 'out bool selected, ReadOnlySpan<byte> s)', 'out bool selected, ReadOnlySpan<byte> s, Wire? wire)')
    text = change(text, 'Field(projection, out bool selected, raw.Span)',
                  'Field(projection, out bool selected, raw.Span, this)')
    text = change(text, r'return (key, Encoding.Latin1.GetString(s[(k + 1)..].Trim(" \t"u8)));',
                  r'''var bytes = s[(k + 1)..].Trim(" \t"u8);
        return (key, key == "host" && wire != null
            ? Owned(bytes, ref wire.previousHost, Encoding.Latin1)
            : Encoding.Latin1.GetString(bytes));''')
    if variant != "shared":
        kind = "ASCII" if variant == "target" else "Latin1"
        text = change(text, 'Ascii.Equals(bytes, prior.AsSpan())',
                      f'(encoding == Encoding.{kind} ? prior.Length == bytes.Length : Ascii.Equals(bytes, prior.AsSpan()))')
    return text


def build(work):
    tree = work / "tree"
    tree.mkdir(parents=True)
    data = subprocess.check_output(["git", "archive", PIN, "src/csharp", "global.json",
                                    "Directory.Build.props", "bench/paired/Paired.csproj"], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=data, check=True)
    library = tree / "src/csharp"
    path = library / "Server.cs"
    original = path.read_text()
    host = tree / "bench/paired"
    shutil.copy(HERE / "Program.cs.in", host / "Program.cs")
    for name in ("stock", "shared", "target", "host"):
        path.write_text(source(original, name))
        compile_project(host if name == "stock" else library / "Http11", work / name)
        if name != "stock":
            for file in FILES[:-1]:
                shutil.copy(work / "stock" / file, work / name)
        print(name, digest(path), digest(work / name / "Http11.dll"), flush=True)
    path.write_text(original)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
