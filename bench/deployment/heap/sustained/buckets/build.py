"""Build disposable stores and four-sender fixtures from the same revision."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess

from bench.csharp.idle_buffers.build import ROOT, build_probe
from bench.csharp.idle_buffers.capacity.build import GROW, HERE as APP

REVISION = "e95d2a66"
ARMS = ("stock", "small")
READ = ("Wire.cs", """            if (input.Length == 0) input = ArrayPool<byte>.Shared.Rent(Http11.Limits.ReadBufferBytes);
            return input.AsMemory(0, Http11.Limits.ReadBufferBytes);""",
        """            const int limit = Http11.Limits.ReadBufferBytes;
            // #296. Only listener reads start small. RFC 9112 §9.3 requires
            // the reader to consume any suffix before replacing its storage.
            if (input.Length == 0)
                input = ArrayPool<byte>.Shared.Rent(idleSlot == null ? limit : 512);
            else if (end == input.Length && end < limit)
            {
                var previous = input;
                input = ArrayPool<byte>.Shared.Rent(limit);
                ArrayPool<byte>.Shared.Return(previous, clearArray: true);
            }
            return input.AsMemory(0, Math.Min(input.Length, limit));""")
START = ("ResponseBuffer.cs", '            Append("HTTP/1.1 "u8);',
         """            // The normal status line starts a response. Other users
            // of Reserve, including the client, keep their initial capacity.
            storage ??= ArrayPool<byte>.Shared.Rent(256);
            Append("HTTP/1.1 "u8);""")


def sources(work):
    archive = subprocess.check_output(["git", "archive", REVISION, "src/csharp", "examples/csharp",
                                       "comparison/boundary/csharp", "Directory.Build.props", "global.json"], cwd=ROOT)
    for name in ARMS:
        root = work / "sources" / name
        root.mkdir(parents=True)
        subprocess.run(["tar", "-x", "-C", root], input=archive, check=True)
        if name == "small":
            for filename, old, new in (READ, START, GROW):
                path = root / "src/csharp" / filename
                text = path.read_text()
                if text.count(old) != 1:
                    raise ValueError(f"review {filename}")
                path.write_text(text.replace(old, new))


def publish(work, support):
    for name in ARMS:
        root = work / "sources" / name
        for binary in ("active", "blood", "rattle", "rattle.verdict", "nginx", "self", "trim", "native"):
            (root / binary).symlink_to(support / binary)
        subprocess.run(["dotnet", "publish", "comparison/boundary/csharp", "-c", "Release",
                        "--disable-build-servers", "-o", root / "jit"], cwd=root, check=True)
        build_probe(work / name, [APP / "Program.cs.in", APP / "Boundary.cs.in"], [], root=root)
        subprocess.run(["dotnet", work / name / "publish/Probe.dll", "check"], check=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("support", type=Path)
    args = parser.parse_args()
    sources(args.work.resolve())
    publish(args.work.resolve(), args.support.resolve())
