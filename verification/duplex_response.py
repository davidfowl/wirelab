"""Check the .NET 11 duplex writer reader transfer and admission block with Lean."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"
DLL = ROOT / "tests/server/duplex/bin/Release/net11.0/Http11.dll"


def inspect(method):
    return json.loads(subprocess.check_output(["dotnet", INSPECT, method, DLL], timeout=30))


def instructions(data, start, end, operands):
    """Keep all bytes except resolved metadata tokens, including branch displacements."""
    raw = bytes.fromhex(data["bytes"])
    code = bytearray(raw[start:end])
    rows = {r["start"]: r for r in data["rows"]}
    if start not in rows or (end != len(raw) and end not in rows):
        raise ValueError("Partial instruction")
    for offset, name in sorted(operands.items(), reverse=True):
        row = rows[start + offset]
        if row["symbol"] != name or row["end"] != start + offset + 5:
            raise ValueError(f"Unexpected metadata operand {row}")
        del code[offset + 1:offset + 5]
    return list(code)


def transfer(field):
    producer = inspect("ProduceAsync")
    rows = producer["rows"]
    invoke = ("Http11.DuplexResponseWriter::System.Threading.Tasks.ValueTask "
              "Invoke(Http11.HttpRequestBody, Http11.HttpResponseBody, System.Threading.CancellationToken)")
    [call] = [r for r in rows if r["symbol"] == invoke]
    [receiver] = [r for r in rows if r["start"] == 8]
    machine, member = receiver["symbol"].split("::")
    if (member != "Http11.HttpResponseBody <>4__this" or
            producer["locals"][1:3] != ["Http11.HttpResponseBody", "System.Threading.CancellationToken"]):
        raise ValueError("Unexpected producer receiver")
    # The same state-machine field supplies the store, null test and callback.
    # The exit of the conditional branch is the ordinary streaming path.
    source = machine + "::Http11.HttpRequestBody input"
    end = call["end"]
    # Also decode the deliberate upload = null control. The load of
    # input (ldarg.0, ldfld) becomes a single ldnull, five bytes shorter.
    start = end - 44
    if any(r["start"] == end - 37 and r["symbol"] == field and r["name"] == "stfld" for r in rows):
        start += 5
        prefix = {2: field}
    else:
        prefix = {2: source, 7: field}
    if any(start < target < end for r in rows for target in r["targets"]):
        raise ValueError("Unexpected entry into the transfer block")
    return instructions(producer, start, end, {
        **prefix, end - start - 31: source, end - start - 23: machine + "::Http11.HttpResponse response",
        end - start - 18: "Http11.HttpResponse::Http11.DuplexResponseWriter get_DuplexWriter()",
        end - start - 12: source, end - start - 5: invoke})


def extract():
    getter = inspect("ReadFailed")
    writer = inspect("SendAsync")
    if getter["locals"] or writer["locals"][1] != "Http11.HttpResponseBody":
        raise ValueError("Unexpected locals")
    field = "Http11.HttpResponseBody::Http11.HttpRequestBody upload"
    [pc] = [row["start"] - 1 for row in writer["rows"] if row["symbol"] == field]
    return (instructions(getter, 0, len(getter["bytes"]) // 2, {
                3: "Http11.HttpRequestBody::ReadFailure failure"}),
            instructions(writer, pc, pc + 31, {
                1: field, 13: "Http11.HttpRequestBody::Boolean get_Failed()",
                20: "Request body read failed", 25: "System.IO.IOException::Void .ctor(System.String)"}),
            transfer(field))


def check(work):
    getter, block, setup = extract()
    print("Http11.dll", hashlib.sha256(DLL.read_bytes()).hexdigest(), flush=True)
    shutil.copy(ROOT / "lean/DuplexResponse.lean", work)
    # Also evaluate two alternate instruction streams. Keep the operands
    # and relative offsets. Invert only the comparison or only brfalse.s.
    inverse = getter.copy()
    inverse[-2] = 1
    reversed_branch = block.copy()
    reversed_branch[10] = 45
    (work / "Extracted.lean").write_text(f"""import DuplexResponse
open DuplexResponse.Admission
theorem linked : Exact {getter} {block} := by unfold Exact; decide
theorem badGetter : ¬ Exact {inverse} {block} := by unfold Exact; decide
theorem badBranch : ¬ Exact {getter} {reversed_branch} := by unfold Exact; decide
theorem binding : Bound {setup} := by unfold Bound; decide
theorem disconnected : ¬ Bound {[7,20,125] + setup[4:]} := by unfold Bound; decide
def checked := afterFailure _ _ _ binding linked
#print axioms disconnected
#print axioms checked
#print axioms badGetter
#print axioms badBranch
""")
    for name in ("DuplexResponse", "Extracted"):
        result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                                cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                                capture_output=True, text=True, timeout=120)
        if result.returncode or "sorryAx" in result.stdout or (
                name == "Extracted" and "'checked'" not in result.stdout):
            raise ValueError(result.stdout + result.stderr)
        print(result.stdout, end="")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))
