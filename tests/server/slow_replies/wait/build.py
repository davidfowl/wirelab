"""Build write-only scheduling alternatives from the same pinned Blood sources."""
import argparse
from pathlib import Path
import subprocess

from ..dispatch.build import PIN, ROOT, STORE, edit
from ..dispatch.capture import digest

POLICIES = ("ordinary", "glance", "park")


def policy(tree, name):
    idle = tree / "src/blood/idle.blood"
    if name == "glance":
        # The upload path earns the original wait, as before.
        edit(idle, ("                    patience = UPLOAD_WAIT_NS",
                    "                    patience = UPLOAD_GLANCE_NS"))
    elif name == "park":
        # Keep the second send after forget_space, the absolute deadline
        # check, the parking charge and the oversized response fallback.
        edit(idle,
             ("""    let patience = if sent == 0 { UPLOAD_GLANCE_NS } else { 0 }
    let taken: u64 = 0
""", ""),
             ("                taken += n\n", ""),
             ("""                if taken >= BODY_RATE_BYTES {
                    taken = 0
                    patience = UPLOAD_WAIT_NS
                }
                if linger_for(peer, true, until, mut patience, listener)? { continue }
""", ""))
    elif name != "ordinary":
        raise ValueError(name)


def prepare(tree, name):
    tree.mkdir()
    source = subprocess.check_output(["git", "archive", PIN, "*.blood"], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=source, check=True)
    policy(tree, name)


def build(tree, name):
    prepare(tree, name)
    for command in (["check"], ["lint"], ["build", "-o", "store"]):
        subprocess.run(["blood", *command], cwd=tree / STORE, check=True)
    print(digest(tree / STORE / "store"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("policy", choices=POLICIES)
    args = parser.parse_args()
    build(args.tree.resolve(), args.policy)
