"""Build the public store twice. Change only where it awaits the final discard loop."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
from textwrap import dedent, indent

from tests.server.admission.probe import ROOT

PIN = "c49d9c92d2ea5cc9d4da21d07efb349ea82642e9"
ARMS = ("stock", "split")


def extract(source):
    start = "                    // A linked source would time its delay by the system clock."
    end = "                    finally { ArrayPool<byte>.Shared.Return(discard, clearArray: true); }"
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError("review the drain boundaries")
    first = source.index(start)
    last = source.index(end, first) + len(end)
    if not source[:first].endswith("socket.Shutdown(SocketShutdown.Send);\n"):
        raise ValueError("expected a half-close immediately before draining")
    body = indent(dedent(source[first:last]), "        ")
    method = """    static async Task DrainAfterSendAsync(Stream stream, ServerOptions settings, CancellationToken abort)
    {
""" + body + """
    }

"""
    insertion = source.index("    internal static async Task Listen(")
    return (source[:insertion] + method + source[insertion:first]
            + "                    await DrainAfterSendAsync(stream, settings, abort);" + source[last:])


def build(work):
    work.mkdir(parents=True, exist_ok=False)
    archive = subprocess.check_output(["git", "archive", PIN, "src/csharp", "comparison/boundary/csharp",
                                       "Directory.Build.props", "global.json"], cwd=ROOT)
    subprocess.run(["go", "build", "-o", work / "active", "bench/scale/active/main.go"], cwd=ROOT, check=True)
    subprocess.run(["go", "build", "-o", work / "churn", "bench/scale/requests/main.go",
                    "bench/scale/requests/wire.go"], cwd=ROOT, check=True)

    def publish(name):
        root = work / name
        root.mkdir()
        subprocess.run(["tar", "-x", "-C", root], input=archive, check=True)
        (root / "active").hardlink_to(work / "active")
        if name == "split":
            server = root / "src/csharp/Server.cs"
            server.write_text(extract(server.read_text()))
        subprocess.run(["dotnet", "publish", "comparison/boundary/csharp", "-c", "Release",
                        "--disable-build-servers", "-o", root / "jit"], cwd=root, check=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(publish, ARMS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    build(parser.parse_args().work.resolve())
