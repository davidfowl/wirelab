"""The asynchronous reader moves from Fill to FillCore in the candidate."""
from pathlib import Path
import re
import subprocess
import sys

from ...inputs import check, compiler_input


def build_id(path):
    lines = subprocess.run(["readelf", "-n", path], text=True, capture_output=True, check=True).stdout
    result, = re.findall(r"Build ID: ([a-f0-9]+)", lines)
    return result


def verify(tree, arm):
    if arm.name == "stock":
        return check(tree, arm)
    if arm.name != "idle" or compiler_input(tree).read_bytes() != (arm / "jit/Http11.dll").read_bytes():
        raise ValueError("unexpected native compilation input")
    binary = tree / "ordinary/Store"
    debug = binary.with_suffix(".dbg")
    if (arm / "Store").read_bytes() != binary.read_bytes() or build_id(binary) != build_id(debug):
        raise ValueError("mismatched binary or symbols")
    symbols = subprocess.check_output(["nm", debug], text=True).splitlines()
    for name in ("Session", "RequestLine", "FillCore", "Fill", "ProcessRequest"):
        expected = int(name in ("Session", "RequestLine", "FillCore"))
        for prefix in ("", "Internal_CompilerGenerated__Module___<Resume>"):
            suffix = f" t {prefix}Http11_Wire__<AsyncCallable>Http11_Wire__{name}"
            if sum(line.endswith(suffix) for line in symbols) != expected:
                raise ValueError(f"unexpected runtime async symbols for {name}")
    print("idle matched managed input, native build ID", build_id(binary))


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
