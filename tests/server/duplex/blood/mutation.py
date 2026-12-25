"""Replay the waiting peer against a temporary build ignoring upload completion."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.server.duplex.blood.run import check

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def experiment(work):
    host = HERE.relative_to(ROOT)
    for directory in (Path("src/blood"), host):
        (work / directory).mkdir(parents=True)
        for source in (ROOT / directory).glob("[!.]*.blood"):
            shutil.copy(source, work / directory)
    (work / "workspace.blood").write_text(
        f'Workspace {{ members: ["src/blood", "{host}"] }}\n')
    path = work / "src/blood/duplex.blood"
    source = path.read_text()
    gate = "complete && read_ok && write_ok && produced"
    if source.count(gate) != 1:
        raise ValueError("Expected one duplex terminal decision")
    path.write_text(source.replace(gate, "(complete || true) && read_ok && write_ok && produced"))
    subprocess.run(["blood", "build", "-o", "duplex"], cwd=work / host, check=True, timeout=300)
    altered = work / host / "duplex"
    for framing in ("fixed", "chunked"):
        # Complete uploads cannot distinguish the builds. Return after
        # reading one byte to make the altered server end the reply early.
        check(altered, framing, "ok")
        check(altered, framing, "early", premature=True)
    print("Ignoring completion permitted the zero chunk and trailers after only the first byte.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        experiment(Path(directory))
