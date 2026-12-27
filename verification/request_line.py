"""Recognize the Release request-line splitter and the span projections in its caller."""
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"
SPAN = "System.ReadOnlySpan`1[System.Byte]"
MEMORY = "System.ReadOnlyMemory`1[System.Byte]"
PAIR = "System.ValueTuple`2[System.Int32,System.Int32]"
INDEX = f"System.MemoryExtensions::Int32 IndexOf[Byte]({SPAN}, Byte)"
SLICE = f"{SPAN}::{SPAN} Slice(Int32)"
TWO = f"{SPAN}::{SPAN} Slice(Int32, Int32)"
ERROR = "System.IO.InvalidDataException::Void .ctor()"
FILL = """ldarg this
        call Wire::System.Threading.Tasks.ValueTask Fill()
        await System.Threading.Tasks.ValueTask
        """


def read(dll, *method):
    return json.loads(subprocess.check_output(["dotnet", INSPECT, *method, dll]))


def check_region(method, start, end, template, symbols, literals=()):
    # Keep branch displacements, stack operations, argument and local indexes
    # exact. Only resolved metadata tokens and extracted immediates may vary.
    raw = bytes.fromhex(method["bytes"])
    rows = {r["start"]: r for r in method["rows"]}
    if start not in rows or (end != len(raw) and end not in rows):
        raise ValueError("Unaligned request-line region")
    for pc, row in rows.items():
        if not start <= pc < end and any(start < t < end for t in row["targets"]):
            raise ValueError("External branch into request-line region")
    if any(start < t < end for t in method["roots"]):
        raise ValueError("Unexpected entry to request-line region")
    actual = bytearray(raw[start:end])
    for offset, expected in symbols.items():
        row = rows[start + offset]
        if row["symbol"] != expected or row["end"] != start + offset + 5:
            raise ValueError(f"Unexpected member at {offset}: {row['symbol']}")
        actual[offset+1:offset+5] = bytes(4)
    for offset in literals:
        if actual[offset] >= 128:
            raise ValueError("Unexpected negative ldc.i4.s")
        actual[offset] = 0
    if actual != bytes.fromhex(template):
        raise ValueError(f"Unrecognized request-line instructions: {actual.hex()}")
    return [raw[start+i] for i in literals]


def translate(method):
    # Two IndexOf calls with bgt.s skipping throw, two Slice(index+1)
    # calls, empty/Contains checks, then (first, first + 1 + next).
    return check_region(method, 0, len(bytes.fromhex(method["bytes"])), """
        02 1f00 2800000000 0a 06 16 3006 7300000000 7a
        0f00 06 17 58 2800000000 0b
        07 1f00 2800000000 0c 08 16 3006 7300000000 7a
        1201 08 17 58 2800000000 0d
        1203 2800000000 2d0a 09 1f00 2800000000 2c06 7300000000 7a
        06 06 17 58 08 58 7300000000 2a
    """, {
        3: INDEX, 13: ERROR, 24: SLICE, 33: INDEX, 43: ERROR, 54: SLICE,
        62: f"{SPAN}::Boolean get_IsEmpty()",
        72: f"System.MemoryExtensions::Boolean Contains[Byte]({SPAN}, Byte)",
        79: ERROR, 91: f"{PAIR}::Void .ctor(Int32, Int32)"
    }, (2, 32, 71))


def check_caller(parser, session):
    """session is a Body. parser is the raw inspection of ParseRequestLine."""
    # Slice the original line at [0,i), [i+1,j), and [j+1,end).
    check_region(parser, 0, 60, """
        02 2800000000 25 7b00000000 0a 7b00000000 0b
        0f00 16 06 2800000000 0c
        0f00 06 17 58 1307 1107 07 1107 59 2800000000 0d
        0f00 07 17 58 2800000000 1304
    """, {1: f"Wire::{PAIR} RequestSeparators({SPAN})",
          7: f"{PAIR}::Int32 Item1", 13: f"{PAIR}::Int32 Item2",
          23: TWO, 42: TWO, 53: SLICE})
    call = f"Wire::System.ValueTuple`3[System.String,System.String,System.Int32] ParseRequestLine({SPAN})"
    # RFC 9112 §2.2. The first nonempty line branches directly to the
    # projection. Otherwise wait for input and let the second read
    # replace the same local. Check both stores and the sole branch to the
    # join. What an await returns is outside this check.
    line = f"{MEMORY} line"
    request = f"""ldarg this
        ldc 1
        call Wire::System.Threading.Tasks.ValueTask`1[{MEMORY}] RequestLine(Boolean)
        await System.Threading.Tasks.ValueTask`1[{MEMORY}]
        stloc {line}"""
    try:
        i = session.only(call) - 18
        block = session.match(i, f"""
            {request}
            ldloca {line}
            call {MEMORY}::Boolean get_IsEmpty()
            brfalse.s
            {FILL}{request}
            ldloca {line}
            call {MEMORY}::{SPAN} get_Span()
            call {call}""")
    except ValueError as error:
        raise ValueError(f"Unrecognized request-line instructions: {error}") from error
    if block[7]["targets"] != [block[16]["start"]] or sum(
            row["targets"].count(block[16]["start"]) for row in session.rows) != 1:
        raise ValueError("Unexpected branch to request-line span")
