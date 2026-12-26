"""Check the Release ProduceAsync normal exit after cleanup, not the async join itself."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from verification.duplex_response import INSPECT, ROOT, instructions

DLL = ROOT / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
BODY = "Http11.HttpResponseBody"
PENDING = BODY + "::System.Threading.Tasks.TaskCompletionSource pending"
FAILED = BODY + "::Boolean failed"
APP = "Http11.ApplicationFailure::Void .ctor(System.String, System.Exception)"
MESSAGE = "Response producer abandoned a write"
SHORT = "Incomplete streaming response"
NULLABLE = "System.Nullable`1[System.Int32]"


def extract(data):
    rows = data["rows"]
    [receiver] = [r for r in rows if r["start"] == 8]
    if (data["locals"][1] != BODY or not receiver["symbol"].endswith("::" + BODY + " <>4__this")
            or instructions(data, 7, 14, {1: receiver["symbol"]}) != [2, 123, 11]):
        raise ValueError("unexpected receiver")
    if not data["locals"][13].startswith("System.Nullable`1[[System.Int32,") or data["locals"][14] != "System.Int32":
        raise ValueError("unexpected remaining-length locals")
    [start] = [r["start"] - 8 for r in rows if r["symbol"] == MESSAGE]
    end = start + 94
    if end not in data["roots"] or any(start <= root < end for root in data["roots"]):
        raise ValueError("unexpected exception region")
    for row in rows:
        if not start <= row["start"] < end and any(start < t < end for t in row["targets"]):
            raise ValueError("branch bypasses the guard")
    return instructions(data, start, end, {
        1: PENDING, 8: MESSAGE, 14: APP, 21: FAILED, 29: BODY + "::" + NULLABLE + " remaining",
        41: NULLABLE + "::Int32 GetValueOrDefault()", 52: NULLABLE + "::Boolean get_HasValue()",
        61: BODY + "::Boolean broken", 68: SHORT, 74: APP, 81: SHORT,
        86: "System.IO.IOException::Void .ctor(System.String)"})


def main():
    data = json.loads(subprocess.check_output(["dotnet", INSPECT, "ProduceAsync", DLL]))
    code = extract(data)
    # The broader 'failed' guard must fail before erasing metadata tokens.
    [message] = [r["start"] for r in data["rows"] if r["symbol"] == MESSAGE]
    [field] = [r for r in data["rows"] if r["start"] == message - 7]
    field["symbol"] = FAILED
    try:
        extract(data)
    except ValueError as error:
        if "Unexpected metadata operand" not in str(error):
            raise
    else:
        raise ValueError("accepted failed in place of pending")
    inverse = code.copy()
    inverse[2] = 45
    source = Path(__file__).with_name("FirstCause.lean").read_text()
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "Check.lean"
        path.write_text(source + f"""
open FirstCause
theorem linked : Correct {code} := normal
theorem altered : ¬ Correct {inverse} := reversed
#print axioms linked
#print axioms altered
""")
        output = subprocess.check_output(["lean", path], text=True, timeout=60)
        if "sorryAx" in output or "'linked'" not in output or "'altered'" not in output:
            raise ValueError(output)
        print(output, end="")
    print("Http11.dll", hashlib.sha256(DLL.read_bytes()).hexdigest(), "rejected failed and inverted guards")


if __name__ == "__main__":
    main()
