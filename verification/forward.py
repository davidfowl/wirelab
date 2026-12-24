"""Recognize the immediate URI and Host argument flow in the .NET client writer."""
import json
import subprocess

from verification.outbound import INSPECT


def extract(assembly):
    data = json.loads(subprocess.check_output(["dotnet", INSPECT, "forward", assembly]))
    rows, code = data["rows"], bytes.fromhex(data["bytes"])
    entry = data["roots"] + [t for r in rows for t in r["targets"]]

    def block(start, expected):
        actual = rows[start:start + len(expected)]
        if ([(r["name"], r["symbol"]) for r in actual] != expected
                or any(actual[0]["start"] < t < actual[-1]["end"] for t in entry)):
            raise ValueError("unexpected forward authority operands")

    # Pin the straight-line prologue, including the one definition of local 2.
    if any(r["flow"] != "Next" and r["flow"] != "Call" for r in rows[:9]) or any(
            0 < t < rows[8]["end"] for t in entry):
        raise ValueError("unexpected entry to request getters")
    block(6, [("ldarg.2", None), ("callvirt", "Http11.ClientRequest::System.String get_ForwardAuthority()"),
              ("stloc.2", None)])
    for row in rows[9:]:
        op = row["name"]
        if op.startswith(("starg", "ldarga")) or op == "stloc.2":
            raise ValueError("argument or destination changed")
        if op in ("stloc", "stloc.s", "ldloca", "ldloca.s"):
            width = 1 if op.endswith(".s") else 2
            if int.from_bytes(code[row["end"] - width:row["end"]], "little") == 2:
                raise ValueError("destination assigned or address taken")

    output = [("ldarg.0", None), ("ldflda", "Wire::ResponseBuffer output")]
    [uri] = [i for i, r in enumerate(rows) if r["symbol"] == "Wire+ResponseBuffer::Void AsciiText(System.String)"
             and rows[i - 1]["name"] == "ldloc.2"]
    block(uri - 3, output + [("ldloc.2", None), ("call", "Wire+ResponseBuffer::Void AsciiText(System.String)")])
    [select] = [i for i, r in enumerate(rows) if r["symbol"] == "Wire::System.String SelectAuthority(System.String, System.String)"]
    block(select - 5, output + [("ldstr", "Host"), ("ldloc.2", None), ("ldarg.1", None),
                                ("call", rows[select]["symbol"]), ("ldc.i4.0", None),
                                ("call", "Wire+ResponseBuffer::Void Field(System.String, System.String, Int32)")])
    end = rows[select]["end"]
    if int.from_bytes(code[end - 4:end], "little") != data["token"] or uri >= select:
        raise ValueError("unexpected authority selector")
    return list(bytes.fromhex(data["selector"]))
