"""Compare ReadMore to the pinned original, allowing only eight specific insertions."""
from bench.deployment.footprint.first_fill.checked.bridge import local, pc, require

# (before stock instruction, number of new instructions)
INSERTIONS = ((16, 12), (25, 63), (73, 2), (81, 7), (91, 5), (134, 2), (144, 5), (161, 5))
SLOTS = (1, 2, 3, 4, 8, 7, 9, 6)
SPAN = "System.Span`1[System.Byte]"
MEM = "System.Memory`1[System.Byte]"
POOL = "System.Buffers.ArrayPool`1[System.Byte]"
TOKEN = "System.Threading.CancellationToken"
TASK = "System.Threading.Tasks.ValueTask`1[System.Int32]"


def move(index, *, entry=False):
    # A jump to the start of a block must still run its new guard.
    return index + sum(size for at, size in INSERTIONS if index > at or (index == at and not entry))


def preserved(a, b):
    require(len(a.rows) == 176 and len(b.rows) == move(176), "ReadMore length")
    for method in (a, b):
        require(method.roots == {0} and not any(method.data[k] for k in ("filters", "catches", "finalizers")),
                "exception regions")
    slots = b.data["locals"]
    require(len(slots) == 10 and slots[0] == "System.Boolean" and slots[5] == "System.Int32"
            and [slots[j] for j in SLOTS] == a.data["locals"], "local types")
    for i, source in enumerate(a.rows):
        target = b.rows[move(i)]
        op = source["name"]
        message = f"changed stock instruction {i}"
        require((source["flow"], source["symbol"]) == (target["flow"], target["symbol"]), message)
        slot = local(a, source)
        if slot is not None:
            require(op.split(".")[0] == target["name"].split(".")[0]
                    and local(b, target) == SLOTS[slot], message)
        elif source["targets"]:
            require(op.removesuffix(".s") == target["name"].removesuffix(".s"), message)
        else:
            require(op == target["name"] and source["slot"] == target["slot"], message)
            if source["symbol"] is None:
                require(a.raw[source["start"]:source["end"]] == b.raw[target["start"]:target["end"]], message)
        expected = [pc(b, move(a.by_pc[t], entry=True)) for t in source["targets"]]
        require(expected == target["targets"], f"changed edge at {i}")


def inserted(b):
    def block(at, code, edges):
        start = move(at, entry=True)
        rows = b.match(start, code)
        require(len(rows) == move(at) - start, f"replacement length {at}")
        for i, r in enumerate(rows, start):
            require(r["targets"] == ([pc(b, edges[i])] if i in edges else []), f"inserted edge {i}")

    block(16, """ldarg.0 this
        ldfld Wire::Boolean active
        brfalse.s
        ldarg.0 this
        ldfld Wire::Http11.ServerOptions options
        ldsfld Wire::Http11.ServerOptions ClientDefaults
        ceq
        ldc 0
        ceq
        br.s
        ldc 0
        stloc.0 System.Boolean compact""", {18: 26, 25: 27})

    # At exhaustion, reuse only an active window with an actual prefix
    # and room left. A zero return must be checked before counting content.
    block(25, f"""ldloc.0 System.Boolean compact
        brfalse.s
        ldarg.0 this
        ldfld Wire::Byte[] splitLine
        brtrue.s
        ldloc.1 System.Int32 count
        ldc 0
        ble.s
        ldloc.1 System.Int32 count
        ldc 8192
        bge.s
        ldarg.0 this
        ldflda Wire::{TOKEN} <token>P
        call {TOKEN}::Void ThrowIfCancellationRequested()
        ldarg.0 this
        ldloc.1 System.Int32 count
        stfld Wire::Int32 pos
        ldarg.0 this
        ldfld Wire::System.IO.Stream <transport>P
        ldarg.0 this
        call Wire::{MEM} get_ReadWindow()
        stloc.s {MEM} #6
        ldloca.s {MEM} #6
        ldloc.1 System.Int32 count
        call {MEM}::{MEM} Slice(Int32)
        ldarg.0 this
        ldfld Wire::{TOKEN} <token>P
        callvirt System.IO.Stream::{TASK} ReadAsync({MEM}, {TOKEN})
        call System.Runtime.CompilerServices.AsyncHelpers::Int32 Await[Int32]({TASK})
        stloc.s System.Int32 received
        ldarg.0 this
        ldloc.1 System.Int32 count
        ldloc.s System.Int32 received
        add
        stfld Wire::Int32 end
        ldloc.s System.Int32 received
        brtrue.s
        newobj System.IO.EndOfStreamException::Void .ctor()
        throw
        ldarg.0 this
        call Wire::Void Arrive()
        br.s
        ldloc.1 System.Int32 count
        brfalse.s
        ldarg.0 this
        ldfld Wire::Byte[] splitLine
        brtrue.s
        ldarg.0 this
        call {POOL}::{POOL} get_Shared()
        ldc 8192
        callvirt {POOL}::Byte[] Rent(Int32)
        stfld Wire::Byte[] splitLine
        ldarg.0 this
        ldfld Wire::Byte[] input
        ldc 0
        ldloc.1 System.Int32 count
        call System.MemoryExtensions::{SPAN} AsSpan[Byte](Byte[], Int32, Int32)
        stloc.s {SPAN} #7
        ldloca.s {SPAN} #7
        ldarg.0 this
        ldfld Wire::Byte[] splitLine
        call {SPAN}::{SPAN} op_Implicit(Byte[])
        call {SPAN}::Void CopyTo({SPAN})""",
        {38: 79, 41: 79, 44: 79, 47: 79, 73: 76, 78: 103, 80: 100, 83: 100})
    require(b.slot("System.Int32 received") == 5 and b.slot(f"{MEM} #6") == 6
            and b.slot(f"{SPAN} #7") == 7, "refill temporaries")

    # Bypass the old rent on the compact path. Skip self-copy only if
    # there is no spill lease and the prefix already occupies [0,count).
    for at, jump, dest in ((73, 149, 158), (134, 224, 233)):
        block(at, "ldloc.0 System.Boolean compact\nbrtrue.s", {jump: dest})
    block(81, """ldarg.0 this
        ldfld Wire::Byte[] splitLine
        brtrue.s
        ldarg.0 this
        ldfld Wire::Int32 pos
        ldloc.1 System.Int32 count
        beq.s""", {160: 165, 164: 183})
    # Select the same owner on a vector append, scalar append and return.
    for at, edge in ((91, 176), (144, 236), (161, 258)):
        block(at, """dup
            brtrue.s
            pop
            ldarg.0 this
            ldfld Wire::Byte[] input""", {edge: edge + 4})


def check(stock, candidate):
    preserved(stock, candidate)
    inserted(candidate)
