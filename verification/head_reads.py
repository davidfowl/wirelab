"""Extract the way from the socket to the first handler call of the C# server.

Two outputs. ReadMoreBytes holds the one literal of the split-line loop that
SplitLine.lean judges, after every other instruction of the line reader has
matched head_reads.cil. SessionPaths holds Wire.Session as a graph for
HeadPaths.lean: each instruction with where it can go next, and a note for each
that says what has been read by then. Lean checks the notes. A wrong note can
only make the proof fail.
"""
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verification.body import VALUE_TASK, Body
from verification.head_path import FILL, MEMORY, SPAN

LISTING = Path(__file__).with_suffix(".cil")
METHODS = ("LineBytes", "ReadLineBytes", "TryBufferedLine", "ReadMore")
READ = f"Wire::System.Threading.Tasks.ValueTask`1[{MEMORY}] RequestLine(Boolean)"
WAIT = f"Wire::{VALUE_TASK} Fill()"
EMPTY = f"{MEMORY}::Boolean get_IsEmpty()"
PARSE = f"Wire::System.ValueTuple`3[System.String,System.String,System.Int32] ParseRequestLine({SPAN})"
# The calls that hand a request to application code.
HANDLERS = re.compile(r"Application::.* (?:Prepare|Respond\w*)\(")
# What Session may call on the connection itself. Only the first two take
# input before a handler runs. A new name stops the extraction.
OWN = {"Fill", "RequestLine", "Settle", "WriteVersionError", "Misdirected", "WriteError", "Write",
       "CheckBodyClock", "get_BodyLimit", "BeginPayload", "AdvancePayload", "Pump", "LastReply", "CloseReplyFile"}
# Static helpers of Wire. They take values, never the connection.
STATIC = {"ParseRequestLine", "Target", "Field", "Host", "OneCredential", "Count", "RequireCodingElements",
          "HandoffAllowed", "SelectAuthority"}


def listing(dll):
    """The four synchronous and async bodies between RequestLine and Fill."""
    lines, reset = [], None
    for name in METHODS:
        body = Body(dll, "read-path", name)
        if len(body.roots) != 1:
            raise ValueError(f"{name} gained an exception region")
        lines.append(name)
        for i, row in enumerate(body.rows):
            operand = row["symbol"] if row["symbol"] is not None else row["slot"]
            if row["name"].startswith("ldc.i4"):
                operand = str(body.number(i))
            before, after = body.rows[max(i - 2, 0):i], body.rows[i + 1:i + 2]
            # After a CR the loop must not copy unchecked bytes. Lean judges
            # the value that this store leaves in `stop`.
            if (name == "ReadMore" and [r["slot"] for r in before] == [None, "System.Int32 afterCR"]
                    and before[-1]["name"].startswith("stloc")
                    and after[0]["slot"] == "System.Int32 stop" and after[0]["name"].startswith("starg")):
                if reset is not None:
                    raise ValueError("Two stores of stop after a CR")
                reset, operand = body.number(i), "LITERAL"
                row = dict(row, name="ldc")
            lines.append(" ".join(map(str, [row["start"], row["name"], *([operand] if operand else []), *row["targets"]])))
    if reset is None:
        raise ValueError("No store of stop after a CR")
    return lines, reset


def line_reader(dll):
    lines, reset = listing(dll)
    expected = LISTING.read_text().splitlines()
    for a, b in zip(lines, expected):
        if a != b:
            raise ValueError(f"The line reader changed: {a!r}, expected {b!r}")
    if len(lines) != len(expected):
        raise ValueError("The line reader changed its length")
    return reset


def line_limit(dll):
    body = Body(dll, "read-path", "LineBytes")
    return body.number(1)


def regions(session):
    """For each instruction the handler and filter entries an exception can reach."""
    clauses = []
    for clause in session.data["filters"]:
        clauses.append((clause["TryOffset"], clause["TryLength"], [clause["FilterOffset"], clause["HandlerOffset"]]))
    for clause in session.data["catches"] + session.data["finalizers"]:
        clauses.append((clause["TryOffset"], clause["TryLength"], [clause["HandlerOffset"]]))
    if session.roots != {0}.union(*(entry for _, _, entry in clauses)):
        raise ValueError("Unexplained exception entry in Session")
    return lambda pc: sorted({e for start, size, entries in clauses if start <= pc < start + size for e in entries})


def graph(session):
    raises = regions(session)
    rows = session.rows
    admit = rows[session.only("Quota::Boolean Admit(UInt32)", "call") + 1]
    [entry] = admit["targets"]
    line = f"{MEMORY} line"
    reads = [i for i, r in enumerate(rows) if r["symbol"] == READ]
    if len(reads) != 3:
        raise ValueError("Expected three reads of a head line")
    raw = rows[reads[2] + 2]["slot"]
    kinds, skip = {}, set()
    for i, kind in zip(reads, ("readLine", "readLine", "readField")):
        slot = line if kind == "readLine" else raw
        session.match(i, f"call {READ}\nawait {VALUE_TASK}`1[{MEMORY}]\nstloc {slot}")
        kinds[i] = kind
    for i, row in enumerate(rows):
        if row["symbol"] == WAIT:
            session.match(i - 1, FILL)
            kinds[i] = "fill"
        elif row["symbol"] == PARSE:
            session.match(i - 2, f"ldloca {line}\ncall {MEMORY}::{SPAN} get_Span()\ncall {PARSE}")
            kinds[i] = "parse"
        elif row["symbol"] and HANDLERS.search(row["symbol"]):
            kinds[i] = "handler"
    # Nothing else stores either line, and no address escapes to a writer.
    for slot, stores in ((line, 2), (raw, 1)):
        if sum(r["slot"] == slot and r["name"].startswith("stloc") for r in rows) != stores:
            raise ValueError(f"Unexpected store of {slot}")
        for i, row in enumerate(rows):
            if row["slot"] == slot and row["name"].startswith("ldloca"):
                if not (rows[i + 1]["symbol"] or "").startswith(MEMORY + "::") or " get_" not in rows[i + 1]["symbol"]:
                    raise ValueError(f"The address of {slot} escapes at {row['start']}")
    for row in rows:
        own = re.match(r"Wire::.* (\w+)(?:\[\S+\])?\(", row["symbol"] or "")
        if own and row["name"] in ("call", "callvirt") and own[1] not in OWN | STATIC:
            raise ValueError(f"Session calls {own[1]}, which may read input")
    result = []
    for i, row in enumerate(rows):
        pc, kind, after = row["start"], kinds.get(i, "plain"), list(row["targets"])
        if row["flow"] in ("Next", "Call", "Cond_Branch", "Meta"):
            after.append(row["end"])
        elif row["flow"] not in ("Branch", "Return", "Throw"):
            raise ValueError(f"Unexpected flow {row['flow']} at {pc}")
        if kind in ("readLine", "readField"):
            after = [rows[i + 2]["end"]]
        elif kind == "fill":
            after = [rows[i + 1]["end"]]
        elif row["name"] in ("brtrue", "brtrue.s", "brfalse", "brfalse.s") and rows[i - 1]["symbol"] == EMPTY:
            slot = rows[i - 2]["slot"]
            if slot not in (line, raw) or rows[i - 2]["name"].split(".")[0] != "ldloca":
                raise ValueError(f"Unknown line at {pc}")
            session.match(i - 2, f"ldloca {slot}\ncall {EMPTY}\n*")
            kind = "testLine" if slot == line else "testField"
            [taken], skipped = row["targets"], row["end"]
            after = [taken, skipped] if row["name"].startswith("brtrue") else [skipped, taken]
        result.append((pc, kind, after, raises(pc)))
    return entry, result


def notes(entry, rows):
    """Follow the graph once. Lean repeats every step of this and trusts none of it."""
    table = {pc: (kind, after, raises) for pc, kind, after, raises in rows}
    moves = {("readLine", 0): 1, ("readLine", 2): 3, ("readField", 4): 5, ("parse", 3): 4, ("handler", 6): 6}
    found, pending = {}, [(entry, 0)]
    while pending:
        pc, phase = pending.pop()
        old = found.get(pc)
        if old is not None and old != phase:
            phase = 3 if {old, phase} == {1, 3} else 7
        if old == phase:
            continue
        found[pc] = phase
        kind, after, raises = table[pc]
        out = [(t, 7) for t in raises]
        if kind == "testLine" and phase == 1:
            out += [(after[0], 2), (after[1], 3)]
        elif kind == "testField" and phase == 5:
            out += [(after[0], 6), (after[1], 4)]
        else:
            to = phase if kind in ("plain", "fill") else moves.get((kind, phase), 7)
            out += [(t, to) for t in after]
        pending += [(t, p) for t, p in out if t != entry]
    return found


def samples(entry, rows):
    """A way through the graph to each handler call, for a request with one field.

    Lean replays them. They show that the model reaches every handler."""
    table = {pc: (kind, after) for pc, kind, after, _ in rows}
    lines, result = ("request", "field", ""), []
    for goal in (pc for pc, (kind, _) in table.items() if kind == "handler"):
        came, pending = {(entry, 0): None}, [(entry, 0)]
        while pending:
            state = pending.pop(0)
            pc, count = state
            if pc == goal:
                path = []
                while came[state] is not None:
                    path.append(state[0])
                    state = came[state]
                result.append(path[::-1])
                break
            kind, after = table[pc]
            if kind in ("testLine", "testField"):
                after = after[:1] if lines[count - 1] == "" else after[1:]
            count += kind in ("readLine", "readField")
            for t in after if count <= len(lines) else ():
                if t != entry and (t, count) not in came:
                    came[t, count] = state
                    pending.append((t, count))
        else:
            raise ValueError(f"No path to the handler call at {goal}")
    return result


def tree(items):
    """A balanced search tree, so that Lean finds an instruction in ten steps."""
    if not items:
        return ".leaf"
    mid = len(items) // 2
    key, value = items[mid]
    return f"(.node {tree(items[:mid])} {key} {value} {tree(items[mid + 1:])})"


def write_session(session, limit, target):
    entry, rows = graph(session)
    found = notes(entry, rows)
    live = [r for r in rows if r[0] in found]
    text = [(pc, f"⟨{pc}, .{kind}, {after}, {raises}⟩") for pc, kind, after, raises in live]
    Path(target).write_text("\n".join([
        "namespace SessionPaths",
        "inductive Kind where",
        "  | plain | fill | readLine | readField | testLine | testField | parse | handler",
        "  deriving DecidableEq",
        "structure Row where",
        "  pc : Nat", "  kind : Kind", "  next : List Nat", "  raise : List Nat",
        "  deriving DecidableEq",
        f"def entry : Nat := {entry}",
        f"def lineBytes : Nat := {limit}",
        f"def handlers : List Nat := {[r[0] for r in live if r[1] == 'handler']}",
        "inductive Tree (α : Type) where", "  | leaf",
        "  | node (l : Tree α) (pc : Nat) (value : α) (r : Tree α)",
        "def rows : Tree Row := " + tree(text),
        "def notes : Tree Nat := " + tree(sorted(found.items())),
        "def samples : List (List Nat) := " + str(samples(entry, rows)),
        "end SessionPaths", ""]))
    return rows, found


def extract(dll, folder):
    folder = Path(folder)
    reset = line_reader(dll)
    (folder / "ReadMoreBytes.lean").write_text(f"def ReadMoreBytes.stopAfterCR : Int := {reset}\n")
    rows, found = write_session(Body(dll), line_limit(dll), folder / "SessionPaths.lean")
    print(len(rows), "instructions in Session,", len(found), "reachable in one request,",
          sum(r[1] == "handler" for r in rows), "handler calls")


if __name__ == "__main__":
    if sys.argv[1] == "--listing":
        LISTING.write_text("\n".join(listing(sys.argv[2])[0]) + "\n")
    else:
        extract(*sys.argv[1:])
