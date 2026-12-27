"""Rebuild the measured stores and keep the IL supplied to the native compiler."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.deployment.heap.sustained.parked.native.build import STORE, verify
from ...edit import PIN, edit
from ...run import BUILDS
from .pins import check, expected


def compiler_input(tree):
    rsp = tree / STORE / "obj/Release/net11.0/linux-x64/native/Store.ilc.rsp"
    options = rsp.read_text(encoding="utf-8-sig").splitlines()
    library = tree / "src/csharp/Http11/bin/Release/net11.0/Http11.dll"
    for prefix, value in (
        ("-o:", "obj/Release/net11.0/linux-x64/native/Store.o"),
        ("--targetos:", "linux"), ("--targetarch:", "x64"),
        ("--runtimeopt:gcServer=", "1"),
        ("--feature:System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeSupported=", "false"),
    ):
        if [x for x in options if x.startswith(prefix)] != [prefix + value]:
            raise ValueError(f"unexpected ILC option {prefix}")
    if ([x for x in options if x.endswith("Http11.dll")] != ["-r:" + str(library)]
            or [x for x in options if not x.startswith("-")] != ["obj/Release/net11.0/linux-x64/Store.dll"]
            or "-O" not in options):
        raise ValueError("unexpected ILC inputs or optimization")
    return library


def build(out):
    out.mkdir()
    data = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                    "src/csharp", str(STORE)])
    for name in BUILDS:
        target = out / name
        target.mkdir()
        with TemporaryDirectory() as folder:
            tree = Path(folder).resolve()
            subprocess.run(["tar", "-x"], input=data, cwd=tree, check=True)
            if name == "inline":
                edit(tree)
            native = tree / "ordinary"
            # Recreate the original PDB document names without relying on that directory.
            subprocess.run(["dotnet", "publish", tree / STORE, "-c", "Release", "--disable-build-servers",
                            "-r", "linux-x64", "--self-contained", "-p:PublishAot=true",
                            "-p:InvariantGlobalization=true", "-p:CppCompilerAndLinker=g++",
                            "-p:ServerGarbageCollection=true", f"-p:PathMap={tree}=/dev/shm/inline.4xY4nhGL",
                            "-o", native], check=True)
            library = compiler_input(tree)
            build_id = verify(native / "Store", False)
            if build_id != expected(name)["build_id"]:
                raise ValueError(f"{name} build ID changed")
            print(name, build_id, flush=True)
            for path in (library, library.with_suffix(".pdb"), native / "Store"):
                shutil.copy2(path, target / path.name)
    check(out)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
