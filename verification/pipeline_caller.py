"""Check immediate pipeline argument construction in development builds."""
from pathlib import Path
import re

from verification.body import TASK, VALUE_TASK, Body


def cil_caller(assembly):
    body = Body(assembly, "PipelineAsync")
    call = "Wire::Byte PipelineAction(Boolean, Boolean, Boolean)"
    token = "Wire::System.Threading.CancellationToken <token>P"
    reply = "System.ValueTuple`4[System.Int32,Mode,System.Int32,System.Boolean]"
    # The close flag waits on the evaluation stack while the reply is read
    # and delivered. Match every instruction from its load to the call, so
    # that nothing between them can replace the first argument.
    try:
        body.match(body.only(call) - 31, f"""
            ldfld {reply}::Boolean Item4
            ldarg this
            ldloc System.Int32 status
            ldloc Mode mode
            ldloc System.Int32 size
            call Wire::{TASK}`1[Http11.ClientResponse] CompleteClientReplyAsync(Int32, Mode, Int32)
            await {TASK}`1[Http11.ClientResponse]
            stloc Http11.ClientResponse response
            ldarg
            ldloc Http11.ClientResponse response
            ldarg this
            ldfld {token}
            callvirt
            await {VALUE_TASK}
            ldarg this
            ldflda {token}
            call System.Threading.CancellationToken::Void ThrowIfCancellationRequested()
            ldloc System.Int32 i
            ldc 1
            add
            ldarg System.String[] methods
            ldlen
            conv.i4
            clt
            ldarg this
            ldfld Wire::Int32 pos
            ldarg this
            ldfld Wire::Int32 end
            ceq
            ldc 0
            ceq
            call {call}""")
        if body.writes("System.String[] methods"):
            raise ValueError("another store reaches the methods")
    except ValueError as error:
        raise ValueError("unexpected CIL pipeline call") from error
    print("CIL pipeline arguments use close, i + 1 < methods.Length and pos != end.")


def blood_caller(body, symbol):
    # The compiler emits a separate loop for each transport. Bind the
    # index used for method selection and the storage passed to client_reply.
    # Code added above the loop moves every register by one distance. Read it
    # from the decision and the field load, then require all the others to agree.
    result, = re.findall(rf"  %r_(\d+) = call fastcc i8 @blood\$wire_wire\.pipeline_action\${symbol}\(", body)
    moved = int(result) - 146
    # The request is selected one register nearer than the rest since the
    # closure for interim replies was added (#342).
    index, = re.findall(rf"  %r_{115 + moved} = load i64, ptr (%slot_\d+), align 8\n", body)
    state, = re.findall(r"  call fastcc void @blood\$wire_wire.client_reply_.*?"
                        rf"i64 %r_{124 + moved}, ptr (%slot_\d+), i1 false,", body)
    field, = re.findall(rf"  %r_{145 + moved}\.b8 = load i8, ptr %gep_f_(\d+), align 1", body)
    template = (Path(__file__).with_name("ir") / "pipeline_caller.template").read_text()
    template = re.sub(r"%(a?r(?:eg)?)_(\d+)", lambda name: f"%{name[1]}_{int(name[2]) + moved}", template)
    template = template.replace("%gep_f_92", "%gep_f_" + field)
    # i + 1 stops the program on overflow. Bind its labels and its source site.
    total, site = re.search(rf"%ovp_(\d+) = call .*?\(i64 %r_{136 + moved}, i64 1\)\n.*?"
                            r"@__blood_trap_integer_overflow\(ptr @([\w.]+)\)", body, re.S).groups()
    template = template.replace("@SUM@", total).replace("@SITE@", site)
    expected = template.replace("@STATE@", state).replace("@INDEX@", index).replace("@ACTION@", symbol)
    if body.count(expected) != 1:
        raise ValueError("unexpected Blood pipeline call")
