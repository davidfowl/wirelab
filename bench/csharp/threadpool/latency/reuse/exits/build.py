"""Compile the same probe with the shipped, success-only and both-exit writers."""
from pathlib import Path
import shutil
import subprocess
import sys

from ..build import BACK, HERE, build_probe, changes

# Exceptional continuation still owns the writer. Do not retry or
# replace the original exception with a later clock or token outcome.
CATCH = """        catch
        {
            if (!Thread.CurrentThread.IsThreadPoolThread) await Task.Yield();
            throw;
        }
        finally"""


def build(work):
    root = Path(__file__).parent
    probe = work / "probe"
    subprocess.run(["dotnet", "build", root / "Exits.csproj", "-c", "Release",
                    "--disable-build-servers", "--artifacts-path", work / "artifacts",
                    "-o", probe], check=True)
    for mode in ("success", "both"):
        edits = changes("reuse")
        if mode == "both":
            if BACK.count("        finally") != 1:
                raise ValueError("review the experimental return guard")
            edits.append(("HttpResponseBody.cs", BACK, BACK.replace("        finally", CATCH)))
        tree = work / mode
        build_probe(tree, [HERE / "Program.cs.in", HERE / "Boundary.cs.in"], edits)
        for name in ("Exits.dll", "Exits.deps.json", "Exits.runtimeconfig.json"):
            shutil.copy(probe / name, tree / "publish")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
