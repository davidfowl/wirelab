"""Relate the Release reader's observed search set and CIL line table to the grammar."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.buffered_line import CAP_BRANCH, translate

BIN = "bin/Release/net11.0"
INSPECT = ROOT / "verification/inspect" / BIN / "Inspect.dll"


def compile_module(work, name, *, reject=None):
    result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                            cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if reject:
        if result.returncode != 1 or not any(reject in line and "sorryAx" in line
                                            for line in result.stdout.splitlines()):
            raise RuntimeError(result.stdout[:2000])
        print("Rejected", reject)
    else:
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout[:3000])
        print(result.stdout, end="")


def write_inputs(work, data, body):
    code, token = (list(bytes.fromhex(data[k])) for k in ("code", "token"))
    if len(data["cells"]) != 512 or len(data["stops"]) != 256:
        raise ValueError("Incomplete line table or search set")
    (work / "LineBytes.lean").write_text(f"""namespace LineBytes
def code : List Nat := {code}
def token : List Nat := {token}
def cells : List Nat := {data['cells']}
end LineBytes
""")
    (work / "SearchBytes.lean").write_text(
        f"def SearchBytes.stops : List Bool := {json.dumps(data['stops'])}\n"
        f"abbrev SearchBytes.fits (n cap : Nat) := n {translate(body)} cap\n")


def replace_opcode(body, pc, old, new, name):
    changed = bytearray.fromhex(body["bytes"])
    if changed[pc] != old:
        raise ValueError(f"Unexpected opcode at {pc}")
    changed[pc] = new
    return dict(body, bytes=changed.hex(), rows=[
        dict(row, name=name) if row["start"] == pc else row for row in body["rows"]])


def check_field_names(work):
    # Keep the token check unchanged but compare only the first four
    # letters. A valid Host-X after Host would become a duplicate Host.
    model = (ROOT / "lean/FieldValue.lean").read_text()
    (work / "FieldValue.lean").write_text(model)
    compile_module(work, "FieldValue")
    key = "if name.map foldAscii = literal"
    if model.count(key) != 1:
        raise ValueError("Missing exact name comparison")
    weakened = model.replace(key, "if (name.take 4).map foldAscii = literal")
    (work / "FieldValue.lean").write_text(weakened)
    compile_module(work, "FieldValue", reject="FieldValue.prefixDistinct")

    shutil.copy(ROOT / "global.json", work)
    for name in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("bin", "obj"))
    source = work / "src/csharp/Server.cs"
    text = source.read_text()
    match = '4 when Ascii.EqualsIgnoreCase(name, "host"u8)'
    if text.count(match) != 1:
        raise ValueError("Missing Host comparison")
    command = ["dotnet", str(work / "tests/library/csharp" / BIN / "Checks.dll"), "field-names"]
    for changed in (False, True):
        if changed:
            source.write_text(text.replace(match, '>= 4 when Ascii.EqualsIgnoreCase(name[..4], "host"u8)'))
        subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release"], cwd=work, check=True)
        result = subprocess.run(command, cwd=work, capture_output=True, text=True, timeout=30)
        if not changed:
            result.check_returncode()
            print(result.stdout, end="")
        elif result.returncode == 0 or "Changed request fields for Host-X at width 1" not in result.stderr:
            raise RuntimeError("Unexpected Host prefix control result " + result.stderr[:500])
        else:
            print("The public handler check rejected treating Host-X as Host.")


def main():
    for project in ("verification/inspect", "src/csharp/Http11", "src/csharp"):
        subprocess.run(["dotnet", "build", project, "-c", "Release"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in ("Policy", "Selector", "StrictLine", "StrictLineIL", "BufferedLine"):
            shutil.copy(ROOT / "lean" / (name + ".lean"), work)
        for name in ("Policy", "Selector", "StrictLine"):
            compile_module(work, name)
        for target in ("Http11/Http11.dll", "Direct.dll"):
            dll = Path(target)
            assembly = ROOT / "src/csharp" / dll.parent / BIN / dll.name
            data = json.loads(subprocess.check_output(["dotnet", INSPECT, "buffered-line", assembly]))
            body = json.loads(subprocess.check_output(["dotnet", INSPECT, "buffered-body", assembly]))
            print(target, data["cases"], "buffer checks and", data["reads"], "reader checks")
            write_inputs(work, data, body)
            for name in ("LineBytes", "StrictLineIL", "SearchBytes", "BufferedLine"):
                compile_module(work, name)

        # Export the cap instead of the search result, leaving the return
        # value and every branch intact. The translator must reject the load.
        altered = replace_opcode(body, 13, 0x06, 0x03, "ldarg.1")
        try:
            translate(altered)
        except ValueError as error:
            if str(error) != "Unexpected buffered line instruction at 13":
                raise
            print("Rejected exporting the cap as the first stop")
        else:
            raise RuntimeError("Accepted an incorrect first stop")

        # Use the actual branch decoder on an isolated bgt.s → bge.s change.
        # With a strict limit even an empty chunk delimiter misses at cap zero.
        altered = replace_opcode(body, CAP_BRANCH, 0x30, 0x2f, "bge.s")
        write_inputs(work, data, altered)
        compile_module(work, "SearchBytes")
        compile_module(work, "BufferedLine", reject="BufferedLine.hit")

        # An early bare LF would disappear inside a buffered line if the
        # search stopped only at CR. Keep the scalar table unchanged.
        data["stops"][10] = False
        write_inputs(work, data, body)
        compile_module(work, "SearchBytes")
        compile_module(work, "BufferedLine", reject="BufferedLine.observed")
        check_field_names(work)


if __name__ == "__main__":
    main()
