"""Build disposable C# field-loop candidates with the public HTTP library settings."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.segments.build import build as socket_build

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
BASE = "6d0ee54b8dfd12041c90bd049b9d4b320585f8b5"
BUILDS = ("before", "buffered", "literal", "folded")
ORIGINAL = 'Ascii.EqualsIgnoreCase(name, "content-length"u8)'
LITERAL = '(name.SequenceEqual("Content-Length"u8) || ' + ORIGINAL + ')'
FOLDED = '''    // Only called from the 14-byte arm. Cover all 14 bytes with two
    // overlapping 8-byte reads. Set the case bit for letters only.
    // The hyphen is byte 7 in the first word and byte 1 in the second.
    static bool IsLength(ReadOnlySpan<byte> name)
    {
        const ulong firstMask = 0x0020202020202020UL;
        const ulong lastMask  = 0x2020202020200020UL;
        return (BinaryPrimitives.ReadUInt64LittleEndian(name) | firstMask) ==
                   BinaryPrimitives.ReadUInt64LittleEndian("content-"u8) &&
               (BinaryPrimitives.ReadUInt64LittleEndian(name[6..]) | lastMask) ==
                   BinaryPrimitives.ReadUInt64LittleEndian("t-length"u8);
    }

'''


def replace(source, old, new):
    if source.count(old) != 1:
        raise ValueError("unexpected field reader: " + old)
    return source.replace(old, new)


def trial(text, name):
    if name == "before":
        return text
    if name == "buffered":
        text = replace(text, "RequestLine(bool first)", "RequestLine(bool first, int stop = -1)")
        text = replace(text, "            return await LineBytes();",
                       "            return first ? await LineBytes() : await ReadMore(Limits.LineBytes, stop);")
        return replace(text, "                    var raw = await RequestLine(false);",
                       """                    if (!TryBufferedLine(Limits.LineBytes, out int stop, out var raw))
                        raw = await RequestLine(false, stop);""")
    if name == "literal":
        return replace(text, ORIGINAL, LITERAL)
    if name == "folded":
        marker = "    // These names must reach the protocol switch even when not selected."
        text = replace(text, marker, FOLDED + marker)
        return "using System.Buffers.Binary;\n" + replace(text, ORIGINAL, "IsLength(name)")
    raise ValueError(name)


def original():
    return subprocess.check_output(["git", "--no-replace-objects", "show", BASE + ":src/csharp/Server.cs"],
                                   cwd=ROOT, text=True)


def build(root, name, socket):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        paths = ("global.json", "Directory.Build.props", "examples/csharp", "src/csharp",
                 "tests/library/csharp/TestConnection.cs")
        sources = subprocess.check_output(["git", "--no-replace-objects", "archive", BASE, *paths], cwd=ROOT)
        subprocess.run(["tar", "-xf", "-"], input=sources, cwd=work, check=True)
        server = work / "src/csharp/Server.cs"
        server.write_text(trial(server.read_text(), name))
        if socket:
            socket_build(work, root / name, False)
            return
        project = work / "examples/csharp"
        shutil.copyfile(HERE / "Probe.cs", project / "Program.cs")
        shutil.copyfile(work / "tests/library/csharp/TestConnection.cs", project / "TestConnection.cs")
        subprocess.run(["dotnet", "build", project, "-c", "Release", "-v:q", "-o", root / name,
                        "-p:UseSharedCompilation=false", "-p:AllowUnsafeBlocks=false"], cwd=work, check=True)
        subprocess.run(["dotnet", root / name / "Example.dll", "--check"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--socket", action="store_true")
    parser.add_argument("--only", choices=BUILDS)
    args = parser.parse_args()
    for candidate in BUILDS:
        if not args.only or args.only == candidate:
            build(args.root.resolve(), candidate, args.socket)
