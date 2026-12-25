"""Rebuild a temporary Blood server without the final close check."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.server.upgrade.blood.run import CHUNKS, check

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
    gate = work / "src/blood/server_handoff.blood"
    source = gate.read_text()
    guard = "if closing { return false }"
    if source.count(guard) != 1:
        raise ValueError("Expected one final closure check")
    gate.write_text(source.replace(guard, "if closing && false { return false }"))
    subprocess.run(["blood", "build", "-o", "upgrade"], cwd=work / host, check=True, timeout=300)
    altered = work / host / "upgrade"
    # Correctly completed requests cannot distinguish these two builds.
    for framing in ("fixed", "chunked"):
        check(altered, "stream", framing, "accept", 101)
    check(altered, "stream", "fixed", "last", 101)
    # Require the precise failure, including the bytes read by the wrong owner.
    # The partial handler reads one byte. The last-data handler reads all three.
    check(altered, "stream", "fixed", "partial", 101, prefix=b"bc")
    check(altered, "stream", "chunked", "last", 101, prefix=CHUNKS.split(b"bc", 1)[1])
    print("Ignoring close passed complete uploads and transferred unread HTTP bytes twice.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        experiment(Path(directory))
