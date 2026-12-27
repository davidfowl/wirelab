"""Publish both apphosts from the same copy. Change only cold-host reporting."""
from pathlib import Path
import shutil
import subprocess
import sys

from ..watch.build import COLD, ROOT, instrument


def prepare(folder):
    folder.mkdir()
    host = folder / COLD.relative_to(ROOT)
    for path in (ROOT / "src/csharp", COLD):
        shutil.copytree(path, folder / path.relative_to(ROOT),
                        ignore=shutil.ignore_patterns("bin", "obj", "*.jsonl"))
    for name in ("Directory.Build.props", "global.json"):
        shutil.copy(ROOT / name, folder)
    # Replace anonymous objects with source-generated JSON in both hosts.
    instrument(host / "Program.cs", [
        ("object Serve(int count)", "Window Serve(int count)"),
        ("return new { offer, start, returned, front, last = count == 0 ? (long?)null : entries.Max(),\n"
         "        done, joined, calls };",
         "return new Window(offer, start, returned, front, count == 0 ? null : entries.Max(),\n"
         "        done, joined, calls);"),
        ("JsonSerializer.Serialize(new { prep, target, cpu, allocated, rss, peak })",
         """JsonSerializer.Serialize(new Report(prep, target, cpu, allocated, rss, peak,
    System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeCompiled,
    System.Runtime.GCSettings.IsServerGC, Environment.Version.ToString()), Archive.Default.Report)"""),
    ])
    (host / "Archive.cs").write_text("""
using System.Text.Json.Serialization;

record Window(long offer, long start, long returned, long? front, long? last,
              long done, long joined, int calls);
record Report(Window? prep, Window target, long cpu, long allocated, long rss, long peak,
              bool jit, bool serverGC, string runtime);

[JsonSerializable(typeof(Report))]
partial class Archive : JsonSerializerContext;
""")
    return host


def publish(folder, host):
    for mode in ("jit", "aot"):
        flags = (["--self-contained", "-p:PublishAot=true", "-p:CppCompilerAndLinker=g++"]
                 if mode == "aot" else ["--no-self-contained"])
        subprocess.run(["dotnet", "publish", "-c", "Release", "--disable-build-servers",
                        "-r", "linux-x64", "--artifacts-path", folder / "artifacts" / mode,
                        "-o", folder / mode, *flags], cwd=host, check=True)


def build(folder):
    publish(folder, prepare(folder))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
