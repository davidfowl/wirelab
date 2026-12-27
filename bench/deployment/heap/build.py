"""Build diagnostic variants in isolated copies of the same C# application."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess

from bench.csharp.idle_buffers.input.build import CLEANUP, READ, WAIT
from ..run import fingerprints


def build(root, original, output):
    fingerprints(original)

    def publish(kind):
        folder = output / kind
        folder.mkdir(parents=True, exist_ok=False)
        for name in ("active", "rattle", "rattle.verdict", "blood", "nginx", "native", "trim", "self"):
            (folder / name).symlink_to(original / name)
        for path in ("src/csharp", "comparison/boundary/csharp"):
            shutil.copytree(root / path, folder / path, ignore=shutil.ignore_patterns("bin", "obj"))
        shutil.copy(root / "Directory.Build.props", folder)
        source = folder / "src/csharp/Wire.cs"
        text = source.read_text()
        if kind != "stock":
            wait = WAIT
            if source.with_name("SocketWatch.cs").exists():
                pattern = "transport is NetworkStream)"
                if wait.count(pattern) != 1:
                    raise ValueError("review the listener types")
                wait = wait.replace(pattern, "transport is NetworkStream or WatchedStream)")
            if kind == "both":
                # Only Fill's idle path can get here. The preceding response
                # is complete and no unread pipelined suffix remains.
                release = "                    input = [];"
                if wait.count(release) != 1:
                    raise ValueError("review the wait experiment")
                wait = wait.replace(release, release + "\n                    output.Dispose();")
            for old, new in ((READ, wait), CLEANUP[1:]):
                if text.count(old) != 1:
                    raise ValueError("review the current reader")
                text = text.replace(old, new)
            source.write_text(text)
        subprocess.run(["dotnet", "publish", "comparison/boundary/csharp", "-c", "Release",
                        "--disable-build-servers", "-o", folder / "jit"], cwd=folder, check=True)
        fingerprints(folder)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(publish, ("stock", "wait", "both")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path, default=Path.cwd())
    args = parser.parse_args()
    build(args.source.resolve(), args.original.resolve(), args.output.resolve())
