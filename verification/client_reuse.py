"""Extract the compiled decisions and check their immediate argument and result flow."""
import re

from verification.blood_grant import compare, definitions, number
from verification.body import TASK, Body


def cil_caller(assembly):
    body = Body(assembly, "ReadClientReplyAsync")
    call = "Wire::Boolean ClientReuse(Boolean, Int32)"
    try:
        body.match(body.only(call) - 7, f"""
            await {TASK}`1[Http11.ClientResponse]
            ldloc System.Boolean close
            ldarg this
            ldfld Wire::Int32 end
            ldarg this
            ldfld Wire::Int32 pos
            sub
            call {call}
            newobj System.ValueTuple`2[Http11.ClientResponse,System.Boolean]::Void .ctor(Http11.ClientResponse, Boolean)
            ret""")
    except ValueError as error:
        raise ValueError("unexpected CIL reuse call") from error
    print("CIL caller builds the response tuple with ClientReuse(close, end - pos).")


def cil_handoff(assembly):
    """Check the straight-line suffix copy in the consumer's Release assembly."""
    body = Body(assembly, "SwitchAsync")
    copy = "Http11.PrefixedStream::Void .ctor(System.IO.Stream, System.ReadOnlyMemory`1[System.Byte])"
    stream = "Http11.PrefixedStream stream"
    # Check the start and count separately. Passing just the transport loses data.
    try:
        i = body.only(copy)
        block = body.match(i - 17, f"""
            await {TASK}
            ldarg this
            ldfld Wire::System.IO.Stream <transport>P
            ldarg this
            ldfld Wire::Byte[] input
            ldarg this
            ldfld Wire::Int32 pos
            ldarg this
            ldfld Wire::Int32 end
            ldarg this
            ldfld Wire::Int32 pos
            sub
            call System.MemoryExtensions::System.Span`1[System.Byte] AsSpan[Byte](Byte[], Int32, Int32)
            stloc
            ldloca
            call System.Span`1[System.Byte]::Byte[] ToArray()
            call System.ReadOnlyMemory`1[System.Byte]::System.ReadOnlyMemory`1[System.Byte] op_Implicit(Byte[])
            newobj {copy}
            stloc {stream}
            ldarg this
            ldfld Wire::Int32 switchStatus
            ldarg this
            ldfld Wire::System.Collections.Generic.List`1[Http11.HttpField] responseFields
            ldloc {stream}
            newobj Http11.ClientHandoff::Void .ctor(Int32, System.Collections.Generic.IReadOnlyList`1[Http11.HttpField], System.IO.Stream)
            ret""")
        if block[13]["slot"] != block[14]["slot"] or body.writes(stream) != [i + 1]:
            raise ValueError("another store reaches the copy")
    except ValueError as error:
        raise ValueError("unexpected CIL handoff copy") from error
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
    # store at offset 50. It does not derive field meanings from type metadata.
    call = f"call fastcc i1 @blood$wire_wire.client_reuse${symbol}("
    flow = (r"  (%r_\d+) = call fastcc i64 @blood\$std\.bytes\.Bytes\.len\$[a-f0-9]+\(ptr %arg_4\)\n"
            r"  (%r_\d+) = " + re.escape(call) + r"i1 %r_\d+, i64 \1\)\n"
            r"  (%gep_f_\d+) = getelementptr inbounds i8, ptr %arg_4, i64 50\n"
            r"  (%bz8_\d+) = zext i1 \2 to i8\n"
            r"  store i8 \4, ptr \3, align 1\n")
    # Two functions have that name, and one of them reads the reply.
    callers = [body for body in callers if call in body]
    if len(callers) != 1 or callers[0].count(call) != 1 or not re.search(flow, callers[0]):
        raise ValueError("unexpected Blood reuse call")
    print("Blood caller passes Bytes.len and stores the returned bit.")
    return bound
