"""Extract the compiled decisions and check their immediate argument and result flow."""
import json
import re
import subprocess

from verification.blood_grant import compare, definitions, number
from verification.outbound import INSPECT


def cil_caller(assembly):
    data = subprocess.check_output(["dotnet", INSPECT, "ReadClientReplyAsync", assembly])
    rows = json.loads(data)["rows"]
    [i] = [j for j, row in enumerate(rows) if row["symbol"] == "Wire::Boolean ClientReuse(Boolean, Int32)"]
    block = rows[i-8:i+2]
    if ([r["name"] for r in block] != ["call", "ldarg.0", "ldfld", "ldloc.1", "ldfld", "ldloc.1",
                                      "ldfld", "sub", "call", "newobj"]
            or block[0]["symbol"] != "System.Runtime.CompilerServices.TaskAwaiter`1[Http11.ClientResponse]::Http11.ClientResponse GetResult()"
            or not re.fullmatch(r"Wire\+<ReadClientReplyAsync>d__\d+::Boolean <close>5__\d+", block[2]["symbol"])
            or block[4]["symbol"] != "Wire::Int32 end" or block[6]["symbol"] != "Wire::Int32 pos"
            or block[-1]["symbol"] != "System.ValueTuple`2[Http11.ClientResponse,System.Boolean]::Void .ctor(Http11.ClientResponse, Boolean)"
            or any(block[0]["start"] < target < block[-1]["end"] for r in rows for target in r["targets"])):
        raise ValueError("unexpected CIL reuse call")
    print("CIL caller builds the response tuple with ClientReuse(close, end - pos).")


def cil_handoff(assembly):
    """Check the straight-line suffix copy in the consumer's Release assembly."""
    data = json.loads(subprocess.check_output(["dotnet", INSPECT, "SwitchAsync", assembly]))
    rows, code = data["rows"], bytes.fromhex(data["bytes"])
    # ldloc.1 carries the Wire receiver. Check the source of the local and
    # the start/count pair separately. Passing just the transport loses data.
    positions = [i for i, r in enumerate(rows) if (r["symbol"] or "").startswith("Http11.PrefixedStream::")]
    if len(positions) != 1:
        raise ValueError("unexpected CIL handoff copy")
    i = positions[0]
    block = rows[i-17:i+10]
    reference = [
        ("call", "System.Runtime.CompilerServices.TaskAwaiter::Void GetResult()"),
        ("ldloc.1", None), ("ldfld", "Wire::System.IO.Stream <transport>P"),
        ("ldloc.1", None), ("ldfld", "Wire::Byte[] input"),
        ("ldloc.1", None), ("ldfld", "Wire::Int32 pos"),
        ("ldloc.1", None), ("ldfld", "Wire::Int32 end"),
        ("ldloc.1", None), ("ldfld", "Wire::Int32 pos"),
        ("sub", None),
        ("call", "System.MemoryExtensions::System.Span`1[System.Byte] AsSpan[Byte](Byte[], Int32, Int32)"),
        ("stloc.s", None), ("ldloca.s", None),
        ("call", "System.Span`1[System.Byte]::Byte[] ToArray()"),
        ("call", "System.ReadOnlyMemory`1[System.Byte]::System.ReadOnlyMemory`1[System.Byte] op_Implicit(Byte[])"),
        ("newobj", "Http11.PrefixedStream::Void .ctor(System.IO.Stream, System.ReadOnlyMemory`1[System.Byte])"),
        ("stloc.3", None),
        ("ldloc.1", None), ("ldfld", "Wire::Int32 switchStatus"),
        ("ldloc.1", None), ("ldfld", "Wire::System.Collections.Generic.List`1[Http11.HttpField] responseFields"),
        ("ldloc.3", None),
        ("newobj", "Http11.ClientHandoff::Void .ctor(Int32, System.Collections.Generic.IReadOnlyList`1[Http11.HttpField], System.IO.Stream)"),
        ("stloc.2", None), ("leave.s", None)]
    # Reject another assignment or an address escape of the receiver local.
    def targets_receiver(row):
        if row["name"] not in ("stloc", "stloc.s", "ldloca", "ldloca.s"):
            return False
        size = 1 if row["name"].endswith(".s") else 2
        return int.from_bytes(code[row["end"] - size:row["end"]], "little") == 1

    epilogue = rows[-8:]
    entries = data["roots"] + [target for r in rows for target in r["targets"]]
    if ([(r["name"], r["symbol"]) for r in block] != reference
            or [r["name"] for r in rows[3:6]] != ["ldarg.0", "ldfld", "stloc.1"]
            or not re.fullmatch(r"Wire\+<SwitchAsync>d__\d+::Wire <>4__this", rows[4]["symbol"] or "")
            or sum(r["name"] == "stloc.1" for r in rows) != 1
            or any(map(targets_receiver, rows))
            or block[-1]["targets"] != [epilogue[0]["start"]]
            or [r["name"] for r in epilogue] != ["ldarg.0", "ldc.i4.s", "stfld", "ldarg.0",
                                                 "ldflda", "ldloc.2", "call", "ret"]
            or not epilogue[-2]["symbol"].endswith("::Void SetResult(Http11.ClientHandoff)")
            or code[block[13]["end"] - 1] != code[block[14]["end"] - 1]
            or any(block[0]["start"] <= target < block[-1]["end"] for target in entries)):
        raise ValueError("unexpected CIL handoff copy")
    print("CIL constructs the returned handoff with a copy of input[pos..end].")


def blood(modules):
    symbol, copies = definitions(modules, "client_reuse")
    bound = number(copies[0], r"icmp eq i64 %r_3, (\d+)")
    for body in copies:
        compare("client_reuse", body, {"EMPTY": bound})
    callers = [body for text in modules.values() for body in re.findall(
        r"^define [^\n]*@blood\$wire_wire\.client_reply_[a-f0-9]+\$[^\n]*\n.*?^}", text, re.M | re.S)]
    # Pinned Blood layout. The receive buffer starts at offset 0 in ClientRead.
    # The check follows the length result into the helper and its bit into the
    # store at offset 49. It does not derive field meanings from type metadata.
    call = f"call fastcc i1 @blood$wire_wire.client_reuse${symbol}("
    flow = (r"  (%r_\d+) = call fastcc i64 @blood\$std\.bytes\.Bytes\.len\$[a-f0-9]+\(ptr %arg_4\)\n"
            r"  (%r_\d+) = " + re.escape(call) + r"i1 %r_\d+, i64 \1\)\n"
            r"  (%gep_f_\d+) = getelementptr inbounds i8, ptr %arg_4, i64 49\n"
            r"  (%bz8_\d+) = zext i1 \2 to i8\n"
            r"  store i8 \4, ptr \3, align 1\n")
    if not callers or any(body.count(call) != 1 or not re.search(flow, body) for body in callers):
        raise ValueError("unexpected Blood reuse call")
    print("Blood caller passes Bytes.len and stores the returned bit.")
    return bound
