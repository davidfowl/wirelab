#!/usr/bin/env python3
"""Install just the C reader proof tools into a new local directory."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import tempfile

# SHA-256 from the CBMC release and Debian Bookworm's signed amd64 index.
CBMC = "https://github.com/diffblue/cbmc/releases/download/cbmc-6.11.0/"
DEBIAN = "https://deb.debian.org/debian/pool/main/"
PACKAGES = [
    (CBMC + "ubuntu-24.04-cbmc-6.11.0-Linux.deb",
     "b3721aa541038384d7801ea3aeabbcddc3e8845ac8f1cbff637cf8dec7481ac8"),
    (DEBIAN + "f/frama-c/frama-c-base_20220511-manganese-3+b4_amd64.deb",
     "38eb425a1140ab9c47d3e45819df87b817b3b7b409bca09e2f6f8d5b27db0d40"),
    (DEBIAN + "f/findlib/libfindlib-ocaml_1.9.6-1+b1_amd64.deb",
     "722e171e23532cf689ffa408286f2d72aa90385d30bb2b58b87749626ac03e91"),
    (DEBIAN + "o/ocamlgraph/libocamlgraph-ocaml-dev_2.0.0-3+b1_amd64.deb",
     "c1dfdbd029100a823f34bdc8154b3538279d0602d6eace0afc7bbbf18b5883d1"),
    (DEBIAN + "p/ppx-deriving/libppx-deriving-ocaml_5.2.1-1+b3_amd64.deb",
     "bfdbae900cc97cd8c76bef2aecaeb4ed575dafcd2b397e16c1a673f74e978952"),
    (DEBIAN + "p/ppx-import/libppx-import-ocaml_1.10.0-1+b1_amd64.deb",
     "3c3caa507d26141032f425318710513293a51c42962989c03ae524e5faaac769"),
    (DEBIAN + "o/ocaml-result/libresult-ocaml_1.5-1+b2_amd64.deb",
     "f8544263127c97a85a9a61ebf8d27a8b46a39fa20a79793a5aa34d10925080c4"),
    (DEBIAN + "y/yojson/libyojson-ocaml_2.0.2-2_amd64.deb",
     "05cc96e402d085e57bfb0eaab9baca031091a81f0ef5fbfb65d6b599ae1ecbfd"),
    (DEBIAN + "o/ocaml-zarith/libzarith-ocaml_1.12-1+b1_amd64.deb",
     "8bf04a496c5a7b4e436c8ac9819705b67dc71328be0d88b1643397de182e17a8"),
    (DEBIAN + "o/ocaml/ocaml-base_4.13.1-4_amd64.deb",
     "c0b44b8aa8045dba80d8328241b439aa8ef47429a87867f1ef2de65f27cb59f5"),
]


def install(dest):
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)
        package = work / "download.deb"
        tree = work / "tools"
        for url, expected in PACKAGES:
            print(url.rsplit("/", 1)[1], flush=True)
            subprocess.run(["curl", "--proto", "=https", "--retry", "3", "-fsSL",
                            "-o", package, url], check=True)
            with package.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError(f"Wrong SHA-256 for {url}")
            subprocess.run(["dpkg-deb", "-x", package, tree], check=True)

        tools = tree / "bin"
        tools.mkdir(exist_ok=True)
        (tools / "cbmc").symlink_to("../usr/bin/cbmc")
        wrapper = tools / "frama-c"
        wrapper.write_text("""#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export FRAMAC_SHARE="$root/usr/share/frama-c"
export FRAMAC_LIB="$root/usr/lib/frama-c"
export FRAMAC_PLUGIN="$FRAMAC_LIB/plugins"
export OCAMLFIND_CONF="$root/findlib.conf"
exec "$root/usr/bin/frama-c" "$@"
""")
        wrapper.chmod(0o755)
        (tree / "findlib.conf").write_text(
            f'path="{dest}/usr/lib/frama-c:{dest}/usr/lib/ocaml"\n')
        tree.rename(dest)
    subprocess.run([dest / "bin/cbmc", "--version"], check=True)
    subprocess.run([dest / "bin/frama-c", "-no-autoload-plugins",
                    "-load-module", "Inout,Eva,Scope", "-version"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("these packages require Linux x86-64")
    if os.path.lexists(args.destination):
        parser.error("choose a new destination")
    install(args.destination.resolve())
