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
