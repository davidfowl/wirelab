"""Check the RC10 buffered request path to the size-line loop in Wire.

The translation trusts reflection, local slots, ordered awaits and standard span
operations. A new compiled shape stops extraction for review. See RequestSizes.
"""
from pathlib import Path
import os
import shutil
import subprocess

from verification import head_reads
from verification.body import Body, VALUE_TASK, write
from verification.head_path import MEMORY, SPAN

FLAG = "Wire::Boolean servingRequest"
PUMP = "Wire::System.Threading.Tasks.Task`1[Http11.HttpField[]] Pump(Mode, Int64, BodyBuffer, System.IO.Stream)"
AVAILABLE = f"Wire::{VALUE_TASK}`1[System.Int32] PayloadAvailable()"
CHUNK = f"Wire::Int64 Chunk({SPAN})"
SOURCE = Path(__file__).resolve().parents[1] / "lean" / "RequestSizes.lean"


def request_mode(session):
    """Every path from admission to Pump must have set the flag on this Wire."""
    store = session.only(FLAG)
    session.match(store - 2, f"ldarg this\nldc 1\nstfld {FLAG}")
    set_at = session.rows[store]["start"]
    index = session.only(PUMP, "call")
    session.match(index - 8, f"""
        ldarg this
        ldloc Mode mode
        ldc 0
        ldloc System.Int32 length
        call System.Math::Int32 Max(Int32, Int32)
        conv.i8
        ldloc BodyBuffer stage
        ldnull
        call {PUMP}
    """)
    pump = session.rows[index]["start"]
    entry, rows = head_reads.graph(session)
    edges = {pc: (normal, raised) for pc, _, normal, raised in rows}
    pending, seen = [(entry, False)], set()
    while pending:
        pc, serving = pending.pop()
        if (pc, serving) in seen:
            continue
        seen.add((pc, serving))
        normal, raised = edges[pc]
        pending.extend((target, serving or pc == set_at) for target in normal if target != entry)
        pending.extend((target, serving) for target in raised if target != entry)
    if (pump, False) in seen or (pump, True) not in seen:
        raise ValueError("expected a reachable buffered pump only in request mode")


def targets(body, start, branches):
    for source, target in branches.items():
        if body.rows[start + source]["targets"] != [body.rows[start + target]["start"]]:
            raise ValueError(f"unexpected branch at {body.rows[start + source]['start']}")


def loop(body):
    """Match one closed block from LineBytes through the only Chunk call.

    Internal branches are relative to the instruction reading 'this'.
    The budget test can only throw or enter the mode test. Only the
    response branch skips the loop. No handler enters in the middle.
    """
    call = body.only(CHUNK, "call")
    start = call - 47
    if body.roots != {0} or body.only(FLAG) != start + 20:
        raise ValueError("unexpected request mode access or exception handler")
    block = body.match(start, f"""
        ldarg this
        call Wire::{VALUE_TASK}`1[{MEMORY}] LineBytes()
        await {VALUE_TASK}`1[{MEMORY}]
        stloc {MEMORY} line
        ldarg this
        ldarg this
        ldfld Wire::Int32 chunkBudget
        ldloca {MEMORY} line
        call {MEMORY}::Int32 get_Length()
        ldc 4
        add
        sub
        stfld Wire::Int32 chunkBudget
        ldarg this
        ldfld Wire::Int32 chunkBudget
        ldc 0
        bge.s
        newobj System.IO.InvalidDataException::Void .ctor()
        throw
        ldarg this
        ldfld {FLAG}
        brfalse.s
        ldloca {MEMORY} line
        call {MEMORY}::{SPAN} get_Span()
        stloc {SPAN} #1
        ldc
        stloc System.Int32 #2
        br.s
        ldloca {SPAN} #1
        ldloc System.Int32 #2
        call {SPAN}::Byte& get_Item(Int32)
        ldind.u1
        call runtime.hexDigit
        brtrue.s
        newobj System.IO.InvalidDataException::Void .ctor()
        throw
        ldloc System.Int32 #2
        ldc
        add
        stloc System.Int32 #2
        ldloc System.Int32 #2
        ldloca {SPAN} #1
        call {SPAN}::Int32 get_Length()
        blt.s
        ldarg this
        ldloca {MEMORY} line
        call {MEMORY}::{SPAN} get_Span()
        call {CHUNK}
        stfld Wire::Int64 payloadLeft
    """)
    targets(body, start, {16: 19, 21: 44, 27: 40, 33: 36, 43: 28})
    if block[-2]["start"] != body.rows[call]["start"]:
        raise ValueError("unexpected size call")
    return dict(start=body.number(start + 25), step=body.number(start + 37), digits=body.data["digits"])


def extract(dll):
    request_mode(Body(dll))
    pump = Body(dll, "read-path", "Pump")
    pump.match(pump.only(AVAILABLE) - 1, f"ldarg this\ncall {AVAILABLE}\nawait {VALUE_TASK}`1[System.Int32]")
    # The loop accepts an empty span vacuously. Chunk throws before parsing it.
    chunk = Body(dll, "chunk")
    chunk.match(0, f"ldarga.s {SPAN} s\ncall isEmpty\nbrtrue.s")
    chunk.match(9, "newobj invalid\nthrow")
    targets(chunk, 0, {2: 9})
    return loop(Body(dll, "read-path", "PayloadAvailable"))


def prove(inputs, work):
    write(work / "SizeBytes.lean", "SizeBytes", inputs)
    shutil.copyfile(SOURCE, work / SOURCE.name)
    env = dict(os.environ, LEAN_PATH=str(work))
    subprocess.run(["lean", "-o", "SizeBytes.olean", "SizeBytes.lean"], cwd=work, env=env,
                   timeout=60, check=True)
    return subprocess.run(["lean", SOURCE.name], cwd=work, env=env, capture_output=True,
                          timeout=90, text=True)


def verify(dll, work):
    inputs = extract(dll)
    result = prove(inputs, work)
    if result.returncode:
        raise ValueError(result.stdout + result.stderr)
    # Change only the translation. A compiler error elsewhere cannot count.
    for name, changed in (("counters", {"step": 2}), ("digits", {"digits": inputs["digits"][:-1]})):
        control = work / name
        control.mkdir()
        rejected = prove(inputs | changed, control)
        report = f"'RequestSizes.{name}' depends on axioms: [sorryAx]"
        if rejected.returncode != 1 or report not in rejected.stdout.splitlines():
            raise ValueError(f"changed {name} was not rejected by its theorem")
    return result.stdout.splitlines()
