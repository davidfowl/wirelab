"""Check immediate pipeline argument construction in development builds."""
import json
from pathlib import Path
import re
import subprocess

from verification.outbound import INSPECT


def cil_caller(assembly):
    data = json.loads(subprocess.check_output(["dotnet", INSPECT, "PipelineAsync", assembly]))
    rows, code = data["rows"], bytes.fromhex(data["bytes"])
    calls = [i for i, row in enumerate(rows)
             if row["symbol"] == "Wire::Byte PipelineAction(Boolean, Boolean, Boolean)"]
    if len(calls) != 1:
        raise ValueError("expected one CIL pipeline decision")
    i, = calls
    block = rows[i-18:i+1]
    expected = ("ldarg.0 ldfld ldarg.0 ldfld ldc.i4.1 add ldarg.0 ldfld ldlen conv.i4 clt "
                "ldloc.1 ldfld ldloc.1 ldfld ceq ldc.i4.0 ceq call").split()
    machine = r"Wire\+<PipelineAsync>d__\d+::"
    if ([r["name"] for r in block] != expected
            or not re.fullmatch(machine + r"Boolean <close>5__\d+", block[1]["symbol"])
            or not re.fullmatch(machine + r"Int32 <i>5__\d+", block[3]["symbol"])
            or not re.fullmatch(machine + r"System.String\[\] methods", block[7]["symbol"])
            or block[12]["symbol"] != "Wire::Int32 pos" or block[14]["symbol"] != "Wire::Int32 end"
            or [r["name"] for r in rows[3:6]] != ["ldarg.0", "ldfld", "stloc.1"]
            or not re.fullmatch(machine + r"Wire <>4__this", rows[4]["symbol"])
            or any(r["name"] in {"stloc.1", "stloc", "ldloca"} or
                   (r["name"] in {"stloc.s", "ldloca.s"} and code[r["end"]-1] == 1)
                   for r in rows[6:])
            or any(block[0]["start"] < target < block[-1]["end"] for r in rows for target in r["targets"])):
        raise ValueError("unexpected CIL pipeline call")
    print("CIL pipeline arguments use close, i + 1 < methods.Length and pos != end.")


def blood_caller(body, symbol):
    # The compiler emits a separate loop for each transport. Bind the
    # index used for method selection and the storage passed to client_reply.
    # Code added above the loop moves every register by one distance. Read it
    # from the decision and the field load, then require all the others to agree.
    result, = re.findall(rf"  %r_(\d+) = call fastcc i8 @blood\$wire_wire\.pipeline_action\${symbol}\(", body)
    moved = int(result) - 146
    index, = re.findall(rf"  %r_{116 + moved} = load i64, ptr (%slot_\d+), align 8\n", body)
    state, = re.findall(r"  call fastcc void @blood\$wire_wire.client_reply_.*?"
                        rf"i64 %r_{124 + moved}, ptr (%slot_\d+), i1 false,", body)
    field, = re.findall(rf"  %r_{145 + moved}\.b8 = load i8, ptr %gep_f_(\d+), align 1", body)
    template = (Path(__file__).with_name("ir") / "pipeline_caller.template").read_text()
    template = re.sub(r"%(a?r(?:eg)?)_(\d+)", lambda name: f"%{name[1]}_{int(name[2]) + moved}", template)
    template = template.replace("%gep_f_92", "%gep_f_" + field)
    expected = template.replace("@STATE@", state).replace("@INDEX@", index).replace("@ACTION@", symbol)
    if body.count(expected) != 1:
        raise ValueError("unexpected Blood pipeline call")
