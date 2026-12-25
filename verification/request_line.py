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
    site, = [r["start"] for r in session["rows"] if r["symbol"] == call]
    # RFC 9112 §2.2. The first nonempty line branches directly to the
    # projection. Otherwise the second await replaces the same local.
    # Check both stores and the sole branch to the join. As before, the
    # awaiter's producer and the async state machine are outside this check.
    result = f"System.Runtime.CompilerServices.ValueTaskAwaiter`1[{MEMORY}]::{MEMORY} GetResult()"
    join = site - 7
    first = join - 115
    check_region(session, first, first + 22, "2800000000 0d 1203 2800000000 2c64 07 17 2800000000", {
        0: result, 8: f"{MEMORY}::Boolean get_IsEmpty()",
        17: f"Wire::System.Threading.Tasks.ValueTask`1[{MEMORY}] RequestLine(Boolean)"})
    check_region(session, join - 6, join, "2800000000 0d", {0: result})
    incoming = [row["start"] for row in session["rows"] if join in row["targets"]]
    if incoming != [first + 13] or join in session["roots"]:
        raise ValueError("Unexpected branch to request-line span")
    check_region(session, join, site + 5, "1203 2800000000 2800000000", {
        2: f"{MEMORY}::{SPAN} get_Span()", 7: call})
