"""Use the archived checks and timing host. Keep the split and altered outcomes."""
from contextlib import redirect_stdout
from pathlib import Path
import sys
from unittest.mock import patch

from bench.csharp.fields.neighbor import run
from .build import FIXTURE


if __name__ == "__main__":
    work = Path(sys.argv[1]).resolve()
    with patch.object(run, "HERE", work / "tree" / FIXTURE), \
            (work / "checks.txt").open("x") as results, redirect_stdout(results):
        run.run(work)
