"""Build the same two store sources as the JIT experiment with Native AOT."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .. import link
from ..build import REVISION, ROOT, variant

STORE = Path("comparison/boundary/csharp")
ARMS = ("stock", "split")


def extract(folder, name):
    data = subprocess.check_output(["git", "archive", REVISION, "src/csharp", str(STORE),
                                    "Directory.Build.props", "global.json", "tests/library/csharp"],
                                   cwd=ROOT)
    subprocess.run(["tar", "-x", "-C", folder], input=data, check=True)
    path = folder / "src/csharp/Server.cs"
    path.write_text(variant(path.read_text(), name))


def publish(source, output):
    subprocess.run(["dotnet", "publish", "-c", "Release", "--disable-build-servers",
                    "-r", "linux-x64", "--self-contained", "-p:PublishAot=true",
                    "-p:CppCompilerAndLinker=g++", "-o", output], cwd=source, check=True)


def verify(store, split):
    debug = store.with_suffix(".dbg")

    def identity(path):
        # A detached symbol file has no program interpreter.
        notes = subprocess.run(["readelf", "-n", path], check=True,
                               capture_output=True, text=True).stdout
        value, = re.findall(r"Build ID: ([a-f0-9]+)", notes)
        return value

    build_id = identity(store)
    if build_id != identity(debug):
        raise ValueError("mismatched symbols")
    lines = subprocess.check_output(["nm", debug], text=True).splitlines()
    for method in ("Session", "RequestLine", "Fill", "ProcessRequest"):
        symbol = f"Http11_Wire__<AsyncCallable>Http11_Wire__{method}"
        for prefix in ("", "Internal_CompilerGenerated__Module___<Resume>"):
            found = sum(line.endswith(" t " + prefix + symbol) for line in lines)
            if found != int(split or method != "ProcessRequest"):
                raise ValueError(f"unexpected runtime async symbols for {method}")
    return build_id


def check_input(tree, name, target):
    # Bind the checked managed method to the actual ILC input, not a JIT sibling.
    rsp = tree / STORE / "obj/Release/net11.0/linux-x64/native/Store.ilc.rsp"
    options = rsp.read_text().splitlines()
    library = tree / "src/csharp/Http11/bin/Release/net11.0/Http11.dll"
    if ("--runtimeopt:gcServer=1" not in options or
            "--feature:System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeSupported=false" not in options
            or [x for x in options if x.endswith("/Http11.dll")] != ["-r:" + str(library)]):
        raise ValueError("review ILC parameters")
    inspector = tree / "inspect"
    inspector.mkdir()
    reader = link.reader(inspector)
    link.runtime(library, reader, name == "split")
    if name == "split":
        link.prove(library, reader, True)
    shutil.copy(library, target / "Http11.dll")


def build(work):
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run(["go", "build", "-o", work / "active", "bench/scale/active/main.go"],
                   cwd=ROOT, check=True)
    for name in ARMS:
        target = work / name
        target.mkdir()
        with TemporaryDirectory(dir=work) as tree:
            extract(Path(tree), name)
            publish(Path(tree) / STORE, target / "native")
            check_input(Path(tree), name, target)
        print(name, verify(target / "native/Store", name == "split"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    build(parser.parse_args().work.resolve())
