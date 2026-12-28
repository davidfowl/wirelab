"""Apply existing worker clocks to the prefix mirror example."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import subprocess
from unittest.mock import patch

from tests.server.admission.client_runqueue import native

from . import build, marks, natural_vacancy as nv, prefix_mirror, reservation, service_build
from ..gates import require

SOURCE = "f5488103922f82dc2fdfca21440a6215f3ca79b7d1e2d8dec059296bc53ccc33"


def helper(folder):
    path = Path(native.__file__).with_name("helper.c")
    # Sparse worktrees can omit the C sources. Use the same tracked blob.
    source = path.read_bytes() if path.exists() else subprocess.check_output(
        ["git", "show", "HEAD:tests/server/admission/client_runqueue/helper.c"], cwd=path.parent)
    require(sha256(source).hexdigest() == SOURCE, "client probe source")
    (folder / "helper.c").write_bytes(source)
    with patch.object(native, "__file__", str(folder / "native.py")):
        return native.build(folder)


def marked(binary):
    original = reservation.guard
    with patch.object(reservation, "guard", lambda src: prefix_mirror.skip(nv.recheck(original(src)))), \
            patch.object(marks, "marks", service_build.observe):
        build.build(binary.resolve(), guarded=True, public=True, marked=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    marked(args.binary)
