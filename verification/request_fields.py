"""Connect the two framing field names to the request selector in one C# kit.

The checked IL blocks below are the translation boundary for RequestFields.
Instruction numbers refer to the inspector's decoded rows, not source lines.
A successful field loop includes every nonempty line returned by RequestLine.
Only the two protocol names matter to this one-way presence result. We trust
the inspector, span and string operations, and ordinary .NET call semantics.
"""
import os
from pathlib import Path
import shutil
import subprocess

from verification.body import Body, write
from verification.head_path import MEMORY, SPAN, READ

PAIR = "System.ValueTuple`2[System.String,System.String]"
FIELD = f"Wire::{PAIR} Field(Http11.HeaderProjection, Boolean ByRef, {SPAN})"
EQ = "System.String::Boolean op_Equality(System.String, System.String)"
FAIL = "System.IO.InvalidDataException::Void .ctor()"
CHAIN = "Wire+TransferChain chain"
LENGTH = "System.Int32 length"
NAME = "System.String name"
VALUE = "System.String value"
PROJECTION = "Http11.HeaderProjection projection"
CTOR = f"{PAIR}::Void .ctor(System.String, System.String)"


def block(body, start, code):
    """Body.match excludes external entries. Also check internal jumps."""
    ops, targets = [], {}
    for line in code.strip().splitlines():
        op, _, target = line.strip().partition(" -> ")
        if target:
            targets[len(ops)] = [body.rows[int(t)]["start"] for t in target.split()]
        ops.append(op)
    rows = body.match(start, "\n".join(ops))
    for i, row in enumerate(rows):
        if row["targets"] != targets.get(i, []):
            raise ValueError(f"{body.name}: unexpected jump at row {start+i}")
    return rows


def switches(protocol, session):
    # Roslyn tests lengths 2 through 14 by switch, then 17 and 19 by
    # comparison. Read the widths rather than assuming both switches agree.
    block(protocol, 0, f"""
        ldarga.s {SPAN} name
        call {SPAN}::Int32 get_Length()
        stloc System.Int32 #1
        ldloc System.Int32 #1
        ldc
        sub
        switch -> 14 95 23 95 32 41 95 95 50 95 95 59 68
        ldloc System.Int32 #1
        ldc
        beq -> 77
        ldloc System.Int32 #1
        ldc 19
        beq -> 86
        br -> 95""")
    block(protocol, 97, """
        ldloc System.String #0
        ret""")
    block(session, 253, f"""
        ldloc {NAME}
        brfalse -> 415
        ldloc {NAME}
        call System.String::Int32 get_Length()
        stloc System.Int32 #53
        ldloc System.Int32 #53
        ldc
        sub
        switch -> 279 415 269 415 274 284 415 415 289 415 415 299 294
        ldloc System.Int32 #53
        ldc
        beq -> 309
        ldloc System.Int32 #53
        ldc 19
        beq -> 304
        br -> 415""")
    return {"lengthWidth": protocol.number(4) + 12, "transferWidth": protocol.number(8),
            "lengthRoute": session.number(259) + 12, "transferRoute": session.number(263)}


def names(protocol, session):
    values = switches(protocol, session)
    for kind, test, use, action in (("length", 68, 294, 352), ("transfer", 77, 309, 398)):
        test_rows = block(protocol, test, f"""
            ldarg {SPAN} name
            ldsflda
            ldc
            newobj {SPAN}::Void .ctor(Void*, Int32)
            call System.Text.Ascii::Boolean EqualsIgnoreCase({SPAN}, {SPAN})
            brfalse.s -> 95
            ldstr
            stloc System.String #0
            br.s -> 97""")
        dispatch = block(session, use, f"""
            ldloc {NAME}
            ldstr
            call {EQ}
            brtrue -> {action}
            br -> 415""")
        literal = bytes.fromhex(test_rows[1]["symbol"])
        if protocol.number(test + 2) != len(literal):
            raise ValueError("unexpected protocol literal width")
        values[kind + "Literal"] = list(literal)
        values[kind + "Key"] = list(test_rows[6]["symbol"].encode("ascii"))
        values[kind + "Dispatch"] = list(dispatch[1]["symbol"].encode("ascii"))
    return values


def projection(field):
    # Follow only successful ProtocolName results. Both projection paths
    # preserve a non-null key, including the length-only shortcut.
    block(field, 0, f"""
        ldarg System.Boolean& selected
        ldarg {PROJECTION}
        ldnull
        ceq
        stind.i1
        ldarg {SPAN} s
        ldc 58
        call System.MemoryExtensions::Int32 IndexOf[Byte]({SPAN}, Byte)
        stloc System.Int32 k
        ldloc System.Int32 k
        ldc 1
        bge.s -> 14
        newobj {FAIL}
        throw
        ldarga.s {SPAN} s
        ldc 0
        ldloc System.Int32 k
        call {SPAN}::{SPAN} Slice(Int32, Int32)
        stloc {SPAN} name
        ldloc {SPAN} name
        call Wire::System.String ProtocolName({SPAN})
        stloc System.String key
        ldarg {PROJECTION}
        brtrue.s -> 30
        ldloc System.String key
        brtrue.s -> 68""")
    block(field, 30, """
        ldloc System.String key
        brtrue.s -> 38""")
    block(field, 38, f"""
        ldarg {PROJECTION}
        ldloc {SPAN} name
        callvirt Http11.HeaderProjection::System.String Match({SPAN})
        stloc System.String match
        ldarg System.Boolean& selected
        ldloc System.String match
        ldnull
        cgt.un
        stind.i1
        ldloc System.String key
        brtrue.s -> 51""")
    block(field, 51, """
        ldloc System.String key
        brtrue.s -> 57""")
    block(field, 57, f"""
        ldarg System.Boolean& selected
        ldind.u1
        brtrue.s -> 68
        ldloc System.String key
        ldstr content-length
        call {EQ}
        brfalse.s -> 68
        ldloc System.String key
        ldstr
        newobj {CTOR}
        ret""")
    block(field, 68, f"""
        ldloc System.String key
        call System.Text.Encoding::System.Text.Encoding get_Latin1()
        ldarga.s {SPAN} s
        ldloc System.Int32 k
        ldc 1
        add
        call {SPAN}::{SPAN} Slice(Int32)
        ldsflda
        ldc 2
        newobj {SPAN}::Void .ctor(Void*, Int32)
        call System.MemoryExtensions::{SPAN} Trim[Byte]({SPAN}, {SPAN})
        callvirt System.Text.Encoding::System.String GetString({SPAN})
        newobj {CTOR}
        ret""")


def field_loop(session):
    # No outside jump past initialization, no other access by reference or
    # assignment within this loop. A later read of chain.Unsupported is fine.
    if session.only(FIELD, "call") != 233 or session.only("Policy::Mode Select(Role, Transfer, Length)") != 446:
        raise ValueError("unexpected field decoder or selector call")
    session.closed(session.rows[181]["start"], session.rows[446]["end"])
    for slot, expected in ((LENGTH, [182, 376]), (CHAIN, [196, 411, 432]),
                           ("System.Boolean coded", [195, 407]), (NAME, [236]), (VALUE, [238])):
        session.slot(slot)
        if [i for i in session.writes(slot) if 181 <= i <= 446] != expected:
            raise ValueError(f"unexpected assignment or address of {slot}")

    # Other fields can throw or continue. They cannot jump past a later
    # field or reenter initialization. Reject unexpected backwards edges.
    for start, end, exits in ((239, 253, (253,)), (269, 294, (314, 325, 331, 338, 347, 415)),
                              (299, 309, (378, 388, 415)), (314, 352, (415,)),
                              (378, 398, (415,)), (420, 432, (432,))):
        for i in range(start, end):
            for pc in session.rows[i]["targets"]:
                target = session.by_pc[pc]
                if not (i < target < end or target in exits):
                    raise ValueError(f"unexpected field loop edge at {i}")
    block(session, 181, f"""
        ldc -1
        stloc {LENGTH}
        ldc 65536
        ldloca {MEMORY} line
        call {MEMORY}::Int32 get_Length()
        sub
        ldc 2
        sub
        stloc System.Int32 budget
        ldc 0
        stloc System.Boolean authorization
        ldc 0
        stloc System.Boolean proxyAuthorization
        ldc 0
        stloc System.Boolean coded
        ldloca {CHAIN}
        initobj Wire+TransferChain
        ldloca Wire+TransferChain preferences
        initobj Wire+TransferChain
        ldc 0
        stloc System.Int32 count""")
    block(session, 202, f"""
        ldarg this
        ldc 0
        call {READ}
        await System.Threading.Tasks.ValueTask`1[{MEMORY}]
        stloc {MEMORY} raw
        ldloc System.Int32 budget
        ldloca {MEMORY} raw
        call {MEMORY}::Int32 get_Length()
        ldc 2
        add
        sub
        stloc System.Int32 budget
        ldloc System.Int32 budget
        ldc 0
        bge.s -> 220
        ldc 431
        newobj Wire+Rejection::Void .ctor(Int32)
        throw
        ldloca {MEMORY} raw
        call {MEMORY}::Boolean get_IsEmpty()
        brtrue -> 420
        ldloc System.Int32 count
        ldc 100
        blt.s -> 229
        ldc 431
        newobj Wire+Rejection::Void .ctor(Int32)
        throw
        ldloc {PROJECTION}
        ldloca System.Boolean selected
        ldloca {MEMORY} raw
        call {MEMORY}::{SPAN} get_Span()
        call {FIELD}
        dup
        ldfld {PAIR}::System.String Item1
        stloc {NAME}
        ldfld {PAIR}::System.String Item2
        stloc {VALUE}""")
    block(session, 352, f"""
        ldloc {LENGTH}
        ldc 0
        blt.s -> 357
        newobj {FAIL}
        throw
        ldloc System.Boolean selected
        brtrue.s -> 374
        ldloca {MEMORY} raw
        call {MEMORY}::{SPAN} get_Span()
        stloc {SPAN} #55
        ldloca {SPAN} #55
        ldloc {NAME}
        callvirt System.String::Int32 get_Length()
        ldc 1
        add
        call {SPAN}::{SPAN} Slice(Int32)
        ldsflda
        ldc 2
        newobj {SPAN}::Void .ctor(Void*, Int32)
        call System.MemoryExtensions::{SPAN} Trim[Byte]({SPAN}, {SPAN})
        call Wire::Int32 Count[Byte]({SPAN})
        br.s -> 376
        ldloc {VALUE}
        call Wire::Int32 Count(System.String)
        stloc {LENGTH}
        br.s -> 415""")
    block(session, 398, f"""
        ldloc System.Boolean legacy
        brfalse.s -> 402
        newobj {FAIL}
        throw
        ldloc System.Boolean coded
        brfalse.s -> 406
        newobj {FAIL}
        throw
        ldc 1
        stloc System.Boolean coded
        ldloc {VALUE}
        call System.MemoryExtensions::System.ReadOnlySpan`1[System.Char] AsSpan(System.String)
        call Wire::Void RequireCodingElements(System.ReadOnlySpan`1[System.Char])
        ldloca {CHAIN}
        ldloc {VALUE}
        ldc 0
        call Wire+TransferChain::Void Push(System.String, Boolean)""")
    block(session, 415, """
        ldloc System.Int32 count
        ldc 1
        add
        stloc System.Int32 count
        br -> 202""")
    block(session, 432, f"""
        ldloca {CHAIN}
        call Wire+TransferChain::Transfer Finish()
        stloc Transfer coding
        ldarg this
        ldc 1
        stfld Wire::Boolean servingRequest
        ldc
        ldloc Transfer coding
        ldloc {LENGTH}
        ldc 0
        blt.s -> 445
        ldc
        br.s -> 446
        ldc 0
        call Policy::Mode Select(Role, Transfer, Length)""")
    return {"requestRole": session.number(438), "validLength": session.number(443),
            "absentLength": session.number(445)}


def transfer(dll):
    # Push sets present before consuming its value. No other direct access
    # in Push. Trust the compiler's property accessors to touch only their
    # backing fields. Finish can report Absent only on state 0 without it.
    push = Body(dll, "read-path", "Push")
    if push.roots != {0} or push.only("Wire+TransferChain::Boolean present") != 5:
        raise ValueError("unexpected transfer presence access")
    block(push, 0, """
        ldloca Wire+TransferChain+<>c__DisplayClass13_0 CS$<>8__locals0
        ldarg System.String s
        stfld Wire+TransferChain+<>c__DisplayClass13_0::System.String s
        ldarg this
        ldc 1
        stfld Wire+TransferChain::Boolean present""")
    # Account for every other use of the struct address. None can replace
    # the whole struct or store through an alias of present.
    if [i for i, r in enumerate(push.rows) if r["slot"] == "this"] != [3, 24, 25, 189, 190, 196, 197, 204, 205]:
        raise ValueError("unexpected transfer receiver access")
    block(push, 24, """
        ldarg this
        ldarg this
        ldfld Wire+TransferChain::Int32 blanks
        ldc 1
        add
        stloc System.Int32 #1
        ldloc System.Int32 #1
        stfld Wire+TransferChain::Int32 blanks""")
    block(push, 189, """
        ldarg this
        ldarg this
        call Wire+TransferChain::Boolean get_Willing()
        ldloc System.Boolean trailer
        or
        call Wire+TransferChain::Void set_Willing(Boolean)""")
    block(push, 196, """
        ldarg this
        ldarg this
        ldfld Wire+TransferChain::Int32 state
        ldloc System.Boolean chunk
        ldc 0
        cgt.un
        call CodingTable::Int32 Step(Int32, Int32)
        stfld Wire+TransferChain::Int32 state
        ldarg this
        ldarg this
        call Wire+TransferChain::Boolean get_Unsupported()
        ldloc System.Boolean chunk
        ldc 0
        ceq
        or
        call Wire+TransferChain::Void set_Unsupported(Boolean)""")
    finish = Body(dll, "read-path", "Finish")
    block(finish, 0, """
        ldarg this
        ldfld Wire+TransferChain::Int32 state
        stloc System.Int32 #1
        ldloc System.Int32 #1
        switch -> 6 12 15 12
        br.s -> 18
        ldarg this
        ldfld Wire+TransferChain::Boolean present
        brtrue.s -> 18
        ldc 0
        stloc Transfer #0
        br.s -> 21
        ldc 2
        stloc Transfer #0
        br.s -> 21
        ldc 1
        stloc Transfer #0
        br.s -> 21
        ldstr
        newobj System.IO.InvalidDataException::Void .ctor(System.String)
        throw
        ldloc Transfer #0
        ret""")


def extract(dll):
    session = Body(dll)
    protocol = Body(dll, "read-path", "ProtocolName")
    projection(Body(dll, "read-path", "Field"))
    transfer(dll)
    return names(protocol, session) | field_loop(session)


def prove(values, work, lean):
    """Use the FramingBridge and Observed just built from this archive."""
    work = Path(work).resolve()
    write(work / "FieldInputs.lean", "FieldInputs", values)
    shutil.copyfile(Path(__file__).resolve().parents[1] / "lean/RequestFields.lean", work / "RequestFields.lean")
    env = dict(os.environ, LEAN_PATH=os.pathsep.join((str(work), str(lean))))
    subprocess.run(["lean", "-o", "FieldInputs.olean", "FieldInputs.lean"], cwd=work, env=env,
                   check=True, timeout=90)
    return subprocess.run(["lean", "RequestFields.lean"], cwd=work, env=env,
                          capture_output=True, text=True, timeout=90)


def verify(dll, work):
    values = extract(dll)
    lean = work.resolve().parent / "lean"
    result = prove(values, work, lean)
    if result.returncode or "sorryAx" in result.stdout:
        raise ValueError(result.stdout + result.stderr)
    # Change only the extracted data. Each must fail the intended theorem.
    for change, theorem, target in (
        ({"lengthRoute": 13}, "names", "seesLength name = named"),
        ({"transferLiteral": values["transferLiteral"][:-1]}, "names", "seesTransfer name = named"),
        ({"validLength": 0}, "conflict", "validLength = some 5"),
    ):
        folder = work / next(iter(change))
        folder.mkdir(exist_ok=True)
        rejected = prove(values | change, folder, lean)
        report = f"'RequestFields.{theorem}' depends on axioms:"
        if (rejected.returncode != 1 or target not in rejected.stdout or not any(
                line.startswith(report) and "sorryAx" in line for line in rejected.stdout.splitlines())):
            raise ValueError(f"changed field input did not fail {theorem}")
    return result.stdout.splitlines()
