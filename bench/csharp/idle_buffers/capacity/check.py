"""Check the public Stream boundary and require the compact-only control to fail there."""
from pathlib import Path
import resource
import subprocess
import sys


def check(work):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    for kind in ("stock", "grow", "compact"):
        result = subprocess.run(["dotnet", work / kind / "publish/Probe.dll", "check"],
                                capture_output=True, text=True, timeout=30)
        if kind == "compact":
            expected = "size=1024, reuse=False, generate=False: expected 1 writes, got 2, handlers=1, fills=0"
            if not result.returncode or expected not in result.stderr:
                raise ValueError("the compact control did not fail at the expected split")
            print("compact rejected at 1024 bytes")
        else:
            result.check_returncode()
            print(kind, "passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
