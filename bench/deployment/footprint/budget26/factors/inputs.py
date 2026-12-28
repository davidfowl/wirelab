"""Bind each store and diagnostic executable to its host and HTTP library inputs."""
from functools import cache
import json
from pathlib import Path
import re
import sys

from ..paced.inputs import HOSTS, STORE, compiler_input
from ..report import HERE, read, require
from ..run import digest, variant

NAMES = ("stock", "projected", "library", "combined")
KINDS = (("ordinary", "Store"), ("probe", "Probe"))


@cache
def previous():
    stages = read(HERE)
    libraries = {variant(r["arm"]): r["hashes"]["Http11.dll"] for r in stages["sampled"]}
    links = {r["hashes"]["Store"]: (variant(r["arm"]), r["probe"])
             for rows in stages.values() for r in rows if r["arm"] != "jit"}
    return libraries, links


def validate(pins):
    executables = {f"{name}/{exe}" for name in NAMES for _, exe in KINDS}
    expected = executables | {"client"} | {f"{name}/Http11.dll" for name in NAMES}
    require(isinstance(pins, dict) and pins.keys() == expected, "build names")
    require(all(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h) for h in pins.values()), "SHA256")
    require(len(set(pins.values())) == 11, "expected eight programs, two libraries and one client")
    libraries, links = previous()
    for name in NAMES:
        arm = "stock" if name in ("stock", "projected") else "combined"
        require(pins[f"{name}/Http11.dll"] == libraries[arm], f"{name} Http11.dll")
        for kind, exe in KINDS:
            prior = links.get(pins[f"{name}/{exe}"])
            require(prior is None or prior == (name, kind == "probe"), f"{name} wrong native arm")


def artifacts(root):
    pins = {"client": digest(root / "client")}
    for name in NAMES:
        host = "stock" if name in ("stock", "library") else "combined"
        for kind, exe in KINDS:
            folder = (root / f"{name}-{kind}").resolve(strict=True)
            tree = (folder / "tree").resolve(strict=True)
            library = digest(compiler_input(tree))
            require(library == digest(folder / "Http11.dll") ==
                    pins.setdefault(f"{name}/Http11.dll", library), f"{name} compiler reference")
            project = tree / STORE
            require(digest(project / "obj/Release/net11.0/linux-x64/Store.dll") ==
                    HOSTS[f"{host}-{kind}"], f"{name} {kind} host")
            binary = digest(folder / "app/Store")
            require(binary == digest(project / "bin/Release/net11.0/linux-x64/native/Store"),
                    f"{name} {kind} published executable")
            pins[f"{name}/{exe}"] = binary
    validate(pins)
    return pins


if __name__ == "__main__":
    print(json.dumps(artifacts(Path(sys.argv[1])), sort_keys=True))
