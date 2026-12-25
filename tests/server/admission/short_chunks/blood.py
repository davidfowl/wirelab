"""Build the Blood adapter with a four-byte reservation in a private workspace."""
from pathlib import Path
import shutil
import subprocess

from tests.server.admission.probe import ROOT, instrument


def build(work: Path, refund: bool) -> list[str]:
    work = work.resolve()
    for folder in ("src/blood", "tests/library/blood"):
        target = work / folder
        target.mkdir(parents=True)
        for source in (ROOT / folder).glob("*.blood"):
            if source.is_file():
                shutil.copy(source, target)
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    app = work / "tests/library/blood"
    instrument(app / "main.blood", [
        ("max_body_bytes: 3, max_buffered_body_bytes: 4",
         "max_body_bytes: 4, max_buffered_body_bytes: 4"),
    ])
    if refund:
        # Preserve the initial charge through Continue and all chunk reads.
        # The existing deferred release must return only the remaining three.
        move = "req.request.body = move data"
        instrument(work / "src/blood/application.blood", [
            (move, """if held && req.chunked && charge == 4 && data.len() == 3 {
                charge = 3
                budget.release(1)
            }
            """ + move),
        ])
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True, timeout=300)
    return [str(app / "checks")]
