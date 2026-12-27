"""Check one specific .NET 11 lowering of the first awaited Wire.Fill."""
from copy import copy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from verification import body, eof_path, head_path, head_reads


def require(ok, what):
    if not ok:
        raise ValueError(what)


def pc(method, i):
    return len(method.raw) if i == len(method.rows) else method.rows[i]["start"]


def local(method, row):
    op = row["name"]
    if not op.startswith(("ldloc", "stloc")):
        return None
    if op[-1].isdigit():
        return int(op[-1])
    width = 1 if op.endswith(".s") else 2
    return int.from_bytes(method.raw[row["end"] - width:row["end"]], "little")


def mapped_regions(method, target, move):
    def translate(offset):
        i = len(method.rows) if offset == len(method.raw) else method.by_pc[offset]
        return pc(target, move(i))

    def map_clause(clause):
        expected = dict(clause)
        for part in ("Try", "Handler"):
            start = clause[part + "Offset"]
            expected[part + "Offset"] = translate(start)
            expected[part + "Length"] = translate(start + clause[part + "Length"]) - translate(start)
        if "FilterOffset" in clause:
            expected["FilterOffset"] = translate(clause["FilterOffset"])
        return expected

    return {k: [map_clause(c) for c in method.data[k]] for k in ("filters", "finalizers", "catches")}


def compare(source, target, i, move, relocate):
    a, b = source.rows[i], target.rows[move(i)]
    op = a["name"]
    what = f"{source.name} instruction {i} ({op})"
    require(a["flow"] == b["flow"] and a["symbol"] == b["symbol"], what)
    slot = local(source, a)
    if slot is not None:
        require(op.split(".")[0] == b["name"].split(".")[0] and
                local(target, b) == relocate(slot), what)
    elif a["targets"]:
        require(op.removesuffix(".s") == b["name"].removesuffix(".s") and
                [pc(target, move(source.by_pc[t])) for t in a["targets"]] == b["targets"], what)
    else:
        require(source.raw[a["start"]:a["end"]] == target.raw[b["start"]:b["end"]], what)


def definite_writes(method, lo, hi, slots):
    """Check every load after forgetting the contents of these slots at entry."""
    raises = head_reads.regions(method)
    entries = {pc(method, lo)}
    for i, row in enumerate(method.rows):
        if not lo <= i < hi:
            entries.update(row["targets"])
            entries.update(raises(row["start"]))
    pending = [(address, frozenset()) for address in entries]
    seen = {}
    while pending:
        address, live = pending.pop()
        index = method.by_pc[address]
        if not lo <= index < hi:
            continue
        if address in seen:
            live &= seen[address]
            if live == seen[address]:
                continue
        seen[address] = live
        row = method.rows[index]
        # Exceptional edges take the state before the instruction. Leave
        # goes directly to its target too, never relying on a finally store.
        pending.extend((t, live) for t in raises(address))
        slot = local(method, row)
        if slot in slots:
            if row["name"].startswith("stloc"):
                live = live | {slot}
            else:
                require(slot in live, f"stale local {slot} at {address}")
        pending.extend((t, live) for t in row["targets"])
        if row["flow"] in ("Next", "Call", "Cond_Branch", "Meta"):
            pending.append((row["end"], live))
    for row in method.rows[lo:hi]:
        if local(method, row) in slots:
            require(row["start"] in seen, "unexplored temporary")


def edge(method, i, op, dest):
    row = method.rows[i]
    require(row["name"].removesuffix(".s") == op and row["targets"] == [pc(method, dest)],
            f"expected {op} from {i} to {dest}")


def bounds(stock):
    reads = [i for i, r in enumerate(stock.rows) if r["symbol"] == head_path.READ]
    require(len(reads) == 3, "request line sites")
    start = reads[0] - 2 - head_path.WAIT_ROWS
    return start, start + 190


def check(stock, inline, fill):
    # Instruction ordinals in the pinned Release build. Only the first
    # ldarg/call/await changes. The empty-line retry remains an actual call.
    start, end = bounds(stock)
    stock.match(start, head_path.FILL)
    require(head_path.waits(stock) == [True, True, False] and
            head_path.waits(inline) == [False, True, False], "unexpected waits")
    require(len(fill.rows) == 192 and len(inline.rows) == len(stock.rows) + 187, "instruction counts")

    def outer(i):
        require(i < start or i >= start + 3, "jump into first wait")
        return i if i < start else i + 187

    def inner(i):
        require(i != 118, "jump into eliminated leave")
        return start + i - (i > 118)

    # The compiler shares Fill's integer catch selector with the later
    # header name length. Relocate every use, then check both lifetimes.
    def caller_slot(slot):
        if slot == 52:
            return 47
        return slot if slot < 45 else slot + (11 if slot < 52 else 10)

    require(len(inline.data["locals"]) == len(stock.data["locals"]) + 10 and
            len(fill.data["locals"]) == 11 and
            inline.data["locals"][45:56] == fill.data["locals"] and
            all(inline.data["locals"][caller_slot(i)] == t for i, t in enumerate(stock.data["locals"])),
            "local types")
    for i in range(len(stock.rows)):
        if not start <= i < start + 3:
            compare(stock, inline, i, outer, caller_slot)
    for i in range(len(fill.rows)):
        if i not in (7, 117, 118, 170, 191):
            compare(fill, inline, i, inner, lambda slot: slot + 45)

    # Both returns join the first RequestLine. Only buffered input jumps.
    require([i for i, row in enumerate(fill.rows) if row["name"] == "ret"] == [7, 191]
            and inner(191) == end and inline.rows[end - 1]["flow"] == "Call", "return sites")
    edge(inline, inner(7), "br", end)

    # After the catch the compiler inverted the integer test and shared
    # a single leave. Both short paths join that leave inside the try.
    fill.match(115, "ldloc System.Int32 #2\nldc 1\nbeq.s\nleave")
    edge(fill, 117, "beq", 119)
    edge(fill, 118, "leave", 184)
    edge(fill, 170, "leave", 184)
    edge(fill, 173, "leave", 184)
    edge(inline, inner(117), "bne.un", inner(173))
    edge(inline, inner(170), "br", inner(173))
    require(inner(117) + 1 == inner(119), "cancellation fallthrough")
    local_regions = mapped_regions(fill, inline, inner)
    surrounding = mapped_regions(stock, inline, outer)
    for kind, clauses in surrounding.items():
        require(inline.data[kind] == local_regions[kind] + clauses, f"changed {kind}")
    require(len(local_regions["filters"]) == len(local_regions["finalizers"]) == 1 and
            not local_regions["catches"], "Fill handlers")
    cleanup = local_regions["finalizers"][0]
    boundary = cleanup["TryOffset"] + cleanup["TryLength"]
    require(cleanup["TryOffset"] <= pc(inline, inner(117)) and
            pc(inline, inner(173)) < boundary == cleanup["HandlerOffset"] and
            boundary + cleanup["HandlerLength"] == pc(inline, inner(184)), "leave scope")
    # An enclosing CLR filter can run before inlined cleanup. Only the
    # type-only Session filter decoded by EOFIL may surround the read.
    active = [c for c in surrounding["filters"] if
              c["TryOffset"] < pc(inline, end) and c["TryOffset"] + c["TryLength"] > pc(inline, start)]
    require(len(active) == 1 and active[0] == surrounding["filters"][-1] and
            active[0]["TryOffset"] <= pc(inline, start) and
            pc(inline, end) <= active[0]["TryOffset"] + active[0]["TryLength"], "outer filter scope")
    for i, row in enumerate(inline.rows):
        if local(inline, row) == 47:
            require(i >= start and not row["name"].startswith("ldloca"), "unexpected shared slot use")
    definite_writes(inline, start, end, range(45, 56))
    definite_writes(inline, end, len(inline.rows), {47})


def validate(stock_dll, candidate_dll):
    stock, inline = body.Body(stock_dll), body.Body(candidate_dll)
    fill = body.Body(stock_dll, "read-path", "Fill")
    require(fill.data == body.Body(candidate_dll, "read-path", "Fill").data, "retry Fill changed")
    check(stock, inline, fill)
    return stock, inline


def extract(stock_dll, candidate_dll, work):
    from .slot import verify

    stock, inline = validate(stock_dll, candidate_dll)
    verify(inline, *bounds(stock))
    # Use the stock program counters as the names of the checked, folded
    # graph. The remaining readers and parser are taken from the candidate.
    head_reads.write_session(stock, head_reads.line_limit(candidate_dll), work / "SessionPaths.lean")

    # The original extractor sees the actual call sites. Its output must
    # agree in every other byte, including the request-line EOF catch.
    head = work / "HeadBytes.lean"
    head_path.extract(body.INSPECT, stock_dll, head)
    with TemporaryDirectory() as folder:
        direct = Path(folder) / head.name
        head_path.extract(body.INSPECT, candidate_dll, direct)
        flag = "def startWaits : Bool := true"
        text = head.read_text()
        require(text.count(flag) == 1 and
                text.replace(flag, "def startWaits : Bool := false") == direct.read_text(),
                "unexpected difference in head inputs")

    # Only the nested cancellation filter belongs to the folded Fill.
    # Keep the actual candidate IL and physical slots for both EOF filters.
    outer = copy(inline)
    outer.data = dict(inline.data, filters=inline.data["filters"][1:])
    eof_path._extract(outer, work / "EOFBytes.lean")


def main(stock, candidate):
    from .prove import prove

    with TemporaryDirectory() as folder:
        work = Path(folder)
        extract(stock, candidate, work)
        prove(candidate, work)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
