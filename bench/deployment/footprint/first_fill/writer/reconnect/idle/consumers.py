"""Replay deterministic deadline schedules and concurrent slot handover on both DLLs."""
from pathlib import Path
import resource
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from ....check import PARKED, PROGRESS, consumer, run
from .edit import PIN
from .run import ARMS


def check(root, tree):
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       PROGRESS, PARKED, "tests/library/csharp"])
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    shutil.copy(root / "stock/jit/Http11.dll", tree)
    parked, progress = consumer(tree, "Parked"), consumer(tree, "Progress")
    for arm in ARMS[:2]:
        library = root / arm / "jit/Http11.dll"
        run(parked, library)
        run(progress, library)
        run(progress, library, limited=True)
        print(arm, "parked reads, concurrent progress and four-slot control passed")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp))
