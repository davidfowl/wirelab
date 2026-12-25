"""Check that Blood gives large request bodies back to the system.

Send a 16 MiB upload on each of many connections, one at a time, and leave
them open. The budget never holds more than one body. The process must not
keep the others. A build without the reservation must fail the same limit."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench.connection_ceiling import run

FILE = "src/blood/server.blood"
RESERVE = "        body.reserve(MAPPED_BODY_BYTES - body.len())\n"
# A thread, the largest buffer below the threshold and the smaller ones
# it outgrew. The altered build keeps about 16 MiB on each connection.
LIMIT_KIB = 1024
COUNTS = (8, 40)


def kept(root):
    probe = root / "bench/connection_ceiling/blood"
    subprocess.run(["blood", "build", "-o", "ceiling"], cwd=probe, check=True, timeout=300, stdout=subprocess.DEVNULL)
    run.SERVERS["Blood"] = [str(probe / "ceiling")]
    low, high = (run.measure("Blood", "uploaded", "-", count)["rss_kib"] for count in COUNTS)
    return (high - low) / (COUNTS[1] - COUNTS[0])


with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "http11"
    for part in ("src/blood", "bench/connection_ceiling/blood"):
        shutil.copytree(ROOT / part, copy / part)
    (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "bench/connection_ceiling/blood"] }\n')
    size = kept(copy)
    if size > LIMIT_KIB:
        raise RuntimeError(f"each connection kept {size:.0f} KiB")
    print(f"kept {size:.0f} KiB per connection after a 16 MiB upload")
    source = (copy / FILE).read_text()
    if source.count(RESERVE) != 1:
        raise RuntimeError("cannot remove the reservation")
    (copy / FILE).write_text(source.replace(RESERVE, ""))
    size = kept(copy)
    if size <= LIMIT_KIB:
        raise RuntimeError(f"not caught: only {size:.0f} KiB per connection")
    print(f"caught: without the reservation each connection kept {size:.0f} KiB")
