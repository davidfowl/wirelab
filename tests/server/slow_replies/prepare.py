"""Stage the measured preimage in an empty tree with optional age inversion."""
import argparse
from pathlib import Path
import subprocess

PIN = "4aec035c2a01f494cace4f152b10883e185b60a0"
ROOT = Path(__file__).resolve().parents[3]
STORE = "comparison/boundary/blood"


def stage(directory, newest):
    directory.mkdir()
    archive = subprocess.check_output(
        ["git", "archive", PIN, "src/blood", "src/rattle", STORE], cwd=ROOT)
    subprocess.run(["tar", "-xC", directory], input=archive, check=True)
    (directory / "workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{STORE}"] }}\n')
    if not newest:
        return
    for path, old, new in (
        ("src/blood/room.blood", "guest.until < least && guest.upload",
         "(least == NEVER || guest.until > least) && guest.upload"),
        ("src/rattle/src/room.rs", "guest.deadline < least", "guest.deadline > least"),
    ):
        source = directory / path
        code = source.read_text()
        if code.count(old) != 1:
            raise ValueError("unexpected age selector")
        source.write_text(code.replace(old, new))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--newest", action="store_true")
    args = parser.parse_args()
    stage(args.directory, args.newest)
