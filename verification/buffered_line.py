"""Check the Release BufferedLength stop assignment and translate its cap branch."""
CAP_BRANCH = 21


def translate(method):
    # Store the search result through argument 2 before any branch. All
    # guard failures return -1, leaving that first stop available on misses.
    raw = bytes.fromhex(method["bytes"])
    rows = method["rows"]
    operations = """ldarg.0 ldsfld call stloc.0
        ldarg.2 ldloc.0 stind.i4
        ldloc.0 ldc.i4.0 blt.s
        ldloc.0 ldarg.1 LIMIT
        ldloc.0 ldc.i4.1 add ldarga.s call bge.s
        ldarga.s ldloc.0 call ldind.u1 ldc.i4.0 call ldc.i4.2 bne.un.s
        ldarga.s ldloc.0 ldc.i4.1 add call ldind.u1 ldc.i4.1 call ldc.i4.3 beq.s
        ldc.i4.m1 ret ldloc.0 ret""".split()
    span = "System.ReadOnlySpan`1[System.Byte]"
    search = "System.Buffers.SearchValues`1[System.Byte]"
    item = span + "::Byte& get_Item(Int32)"
    step = "LineTable::Int32 Step(Int32, Int32)"
    targets = {17: [73], CAP_BRANCH: [73], 33: [73], 51: [73], 71: [75]}
    symbols = {1: f"Wire::{search} LineStops",
               6: f"System.MemoryExtensions::Int32 IndexOfAny[Byte]({span}, {search})",
               28: span + "::Int32 get_Length()", 38: item, 45: step, 58: item, 65: step}
    if len(raw) != 77 or len(rows) != len(operations):
        raise ValueError("Changed buffered line method size")
    branch = None
    for row, expected in zip(rows, operations):
        pc = row["start"]
        if expected == "LIMIT":
            if pc != CAP_BRANCH or row["name"] not in ("bgt.s", "bge.s"):
                raise ValueError("Unrecognized cap guard")
            branch = expected = row["name"]
        if (row["name"] != expected or row["targets"] != targets.get(pc, []) or
                row["symbol"] != symbols.get(pc) or (expected == "ldarga.s" and raw[pc + 1] != 0)):
            raise ValueError(f"Unexpected buffered line instruction at {pc}")
    # The index is nonnegative on this edge and the caller supplies a
    # nonnegative cap. Invert the signed branch to the rejection block.
    return {"bgt.s": "≤", "bge.s": "<"}[branch]
