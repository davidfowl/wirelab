"""Check both ILC inputs and report whether each native link matches its previous run."""
from pathlib import Path
import sys

from ...first_fill.checked.native.build import STORE, compiler_input, verify
from ..report import HERE, read, require
from ..run import digest, variant

# Store.dll is different for each application and each diagnostics mode.
# These are the managed host inputs from the paced rebuild of budget26/build.sh.
HOSTS = {
    "stock-ordinary": "42adb38e74697fc4297a52e3f33fd351773638c05df7b623ca51655cdd6c5113",
    "stock-probe": "6f8bb4cf68a9589dde55fb6eaff5c652291790f884d969e8263f0209b5943ada",
    "combined-ordinary": "7bdd90c5c02da59d02ff42d1f9daa893e073faa2d163ab55c56ab9584822651c",
    "combined-probe": "ef7ffeacc6297573ef44a96f981450ab68b78a1c0d2f4843dc9e31121dc7db0c",
}


def check(root):
    stages = read(HERE)
    libraries = {variant(row["arm"]): row["hashes"]["Http11.dll"] for row in stages["sampled"]}
    links = {(variant(row["arm"]), row["probe"]): row["hashes"]["Store"]
             for rows in stages.values() for row in rows if row["arm"] != "jit"}
    seen = set()
    for name, host in HOSTS.items():
        arm, kind = name.split("-")
        folder = root / name
        tree = folder / "tree"
        library = compiler_input(tree)
        require(digest(library) == digest(folder / "Http11.dll") == libraries[arm], f"{name} library")
        require(digest(tree / STORE / "obj/Release/net11.0/linux-x64/Store.dll") == host, f"{name} host")

        binary = folder / "app/Store"
        linked = digest(binary)
        require(linked == digest(tree / STORE / "bin/Release/net11.0/linux-x64/native/Store"), f"{name} copy")
        same = linked == links[arm, kind == "probe"]
        require(linked not in seen and (same or linked not in links.values()), f"{name} wrong native arm")
        seen.add(linked)
        print(name, "ILC inputs matched, build ID", verify(binary, False),
              "native SHA256", linked, "matches archive" if same else "differs from archive")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
