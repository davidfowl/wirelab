"""Run Blood's line tests on the short-prefix design and two disposable edits."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ...slow_replies.dispatch.build import ROOT, edit
from .timing import SHORT

GUARD = "if bytes.len > MAX_LINE_BYTES {"
CASES = (
    ("original", None, None),
    ("one byte late", "if bytes.len > MAX_LINE_BYTES + 1 {",
     "only the current line counts toward the extension limit"),
    ("skip byte checks", "if bytes.len <= MAX_LINE_BYTES { return true }\n    " + GUARD,
     "a short prefix still checks new bytes after CR"),
)


def run():
    source = subprocess.check_output(["git", "archive", SHORT["cursor"], "src/blood/*.blood"], cwd=ROOT)
    for name, change, expected in CASES:
        with TemporaryDirectory() as folder:
            subprocess.run(["tar", "-xC", folder], input=source, check=True)
            library = Path(folder) / "src/blood"
            if change:
                edit(library / "idle.blood", (GUARD, change))
            result = subprocess.run(["blood", "test", "idle_tests.blood"], cwd=library, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            print(name, result.returncode, result.stdout, flush=True)
            failures = int(change is not None)
            summary = f"executed=4 passed={4-failures} failed={failures} skipped=0 refused=0"
            if result.returncode != failures or summary not in result.stdout:
                raise ValueError(name)
            if expected and f"assert failed in wire:wire.{expected}#" not in result.stdout:
                raise ValueError(f"wrong failure for {name}")


if __name__ == "__main__":
    run()
