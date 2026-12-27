"""Apply only the stated overlays to a clean tree. Check scope and source identity."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..report import require

ROOT = Path(__file__).resolve().parent.parent
ARM = "worker_accept"
BASE = ("parked_collect/charged", "shared_stage/shared", "idle_return/idle",
        "keep_one/guard", "resident_entry/park", "worker_pages/cross")
PIN = "2164d6013c05ae68da8fdc894a9d5766e6bee9d7"
SOURCES = {
    "src/room.rs": "130e5bfbfe97f3a597ac0f92a61d2274efd51c24578cae8a2cc5115a9b67be21",
    "src/lib.rs": "e698469d8dc44fea1b499b381e672a4143f0dddcfb96e124afacdc35428b009b",
    "src/request_body.rs": "ab8d70a9ce7d6d8bcc3d812596ba45baa2bbde4d4afcbf3d9670424209a93bea",
    "src/shutdown.rs": "d649f1636ffe803a70cb6f4aea9930e293db4511b84047ea1f8aec4ba188f271",
}
ADAPTERS = {
    "port": "8a01ba996035bbe15faa4dea96c31465bc33a6c1c9feb0294a673c02c1d1cafd",
    "narrow": "9f7a835b7579f902e3b6e4b2beda4ac21bff9acdbf8d7951802e18d2b39eee3c",
    "narrow_hold": "4ffbd3d16eecc84ace1f3923a51848585c04b18e040048f636c25ecbf2116373",
    "port_hold": "8c41344141956dc9a803fe1277eebc51910b5548a58d4f413092ecfef65b4609",
    "transfer": "cf5c8902df247e3ac6e41019cb111b0eb0327d0ae73328dcc03247f9e36e9e07",
}


def edits(name):
    lines = (ROOT / (name + ".patch")).read_text().splitlines()
    return [s for s in lines if s.startswith(("+", "-"))]


def check():
    # #276 changed constructor and accept context. Require identical
    # edited lines (including affected file names) to the old gate.
    require(edits("active_return/active") == edits(f"{ARM}/port"), "different gate")
    with TemporaryDirectory() as tmp:
        tree = Path(tmp)
        archive = subprocess.check_output(["git", "archive", PIN, "src/rattle"])
        subprocess.run(["tar", "-xC", tree], input=archive, check=True)
        root = tree / "src/rattle"

        def snapshot():
            return {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
                    for p in root.rglob("*") if p.is_file()}

        original = snapshot()

        def apply(name, reverse=False):
            command = ["git", "apply", *(["--reverse"] if reverse else []), ROOT / (name + ".patch")]
            subprocess.run(command, cwd=tree, check=True)

        changes = (*BASE, f"{ARM}/port", f"{ARM}/prefix")
        for path in changes:
            apply(path)
        result = snapshot()
        require(result == {**original, **SOURCES}, "library scope")
        print("library", SOURCES)
        for arm, patches in (
            ("port", ()), ("narrow", (f"{ARM}/narrow",)),
            ("narrow_hold", (f"{ARM}/narrow", "activation/hold")),
            ("port_hold", ("activation/hold",)), ("transfer", (f"{ARM}/handover",)),
        ):
            for path in patches:
                apply(path)
            file = "checks/activation.rs" if arm == "transfer" else "checks/soak.rs"
            build = snapshot()
            require(build == {**result, file: ADAPTERS[arm]}, "adapter scope")
            print(arm, file, build[file])
            for path in reversed(patches):
                apply(path, True)
        for path in reversed(changes):
            apply(path, True)
        require(original == snapshot(), "source restoration")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    check()
