"""Apply the isolated #382 adapter to an unmodified 9b7fcb98 Rattle export."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BASE = "cf5c3db31d1de0a600c0b065344fe7523b3a04c5"
CURRENT = "9b7fcb9842410e27b2f5a0549cb0c3ce1e23940f"
PATCHES = (
    "scale/rattle_claim_expiry/adapter.patch",
    "scale/rattle_claim_expiry/trace.patch",
    "scale/rattle_claim_expiry/guard.patch",
    "scale/rattle_ready_helper/helper.patch",
    "scale/rattle_ready_helper/reserve.patch",
    "rattle/ready_probe/probe.patch",
    "rattle/local_probe/local.patch",
    "rattle/follow/follow.patch",
)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=HERE.parents[2])


def apply(root, file):
    subprocess.run(["patch", "-s", "--fuzz=0", "-p1", "-d", root], input=file.read_bytes(), check=True)


def assemble(root, cached):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        subprocess.run(["tar", "-xC", work], input=git("archive", BASE, "src/rattle"), check=True)
        for patch in PATCHES:
            apply(work, HERE.parents[1]/patch)
        for file in (work/"src/rattle").rglob("*"):
            if not file.is_file():
                continue
            path = file.relative_to(work)
            before = git("show", f"{BASE}:{path}")
            if before == file.read_bytes():
                continue
            target = root/path
            if target.read_bytes() != git("show", f"{CURRENT}:{path}"):
                raise ValueError(f"expected unmodified input {path}")
            if before == target.read_bytes():
                merged = file.read_bytes()
            else:
                if path.name not in ("room.rs", "lib.rs"):
                    raise ValueError(f"unexpected concurrent change {path}")
                ancestor = work/"original"
                ancestor.write_bytes(before)
                merged = subprocess.check_output(["git", "merge-file", "-p", file, ancestor, target])
            target.write_bytes(merged)
            print(path, sha256(merged).hexdigest())
    if cached:
        apply(root, HERE/"cache.patch")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--cached", action="store_true")
    args = parser.parse_args()
    assemble(args.root.resolve(), args.cached)
