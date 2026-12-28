"""Check the watched idle retry in the measured .NET 11 library."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from shutil import copy
import subprocess
from tempfile import TemporaryDirectory

from verification.body import Body, INSPECT

TOKEN = "System.Threading.CancellationToken"
MEMORY = "System.Memory`1[System.Byte]"
READY = "System.Threading.Tasks.ValueTask`1[System.Int32]"
RECEIVE = f"WatchedStream+ReadSide::Boolean ReadReady({MEMORY}, {TOKEN}, Int32 ByRef)"


def inspector(folder):
    # Extend the reader selector on a private copy. Keep the stock decoder.
    src = INSPECT.parents[3]
    for name in ("Inspect.csproj", "BufferedLine.cs"):
        copy(src / name, folder)
    program = (src / "Program.cs").read_text()
    for old, new in (
        ('or "Fill", _];', 'or "Fill" or "ReadReady" or "Try", _];'),
        ('// An async method must', '''if (args[0] == "Try" && method.GetBaseDefinition().DeclaringType != asm.GetType("SocketWatch+Side", true))
        throw new InvalidDataException("Expected override of Side.Try");
    // An async method must'''),
        ('if (reading) {', '''if (reading) {
    if (args[0] is "ReadReady" or "Try") {
        wire = asm.GetType("WatchedStream+ReadSide", true)!;
        if (!wire.IsSealed) throw new InvalidDataException("Expected sealed reader");
    }'''),
    ):
        if program.count(old) != 1:
            raise ValueError("review inspector")
        program = program.replace(old, new)
    (folder / "Program.cs").write_text(program)
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=folder, check=True)
    return folder / "bin/Release/net11.0/Inspect.dll"


def check(method, reload, common=False):
    stream = "ldarg.0 this\nldfld Wire::System.IO.Stream <transport>P"
    transport = "isinst WatchedStream"
    finish = "brfalse.s\nbr"
    if common:
        # One empty read for either socket type. Test the type again
        # after the await. Only the watched path can retry.
        transport = """stloc.3 System.IO.Stream #3
            ldloc.3 System.IO.Stream #3
            isinst System.Net.Sockets.NetworkStream
            brtrue.s
            ldloc.3 System.IO.Stream #3
            isinst WatchedStream"""
        guard = f"brfalse.s\n{stream}"
        reader = f"""{stream}
            isinst WatchedStream
            stloc.s WatchedStream watched
            ldloc.s WatchedStream watched
            brfalse.s
            ldloc.s WatchedStream watched"""
        # A successful receive skips ordinary input. False falls through
        # to the backward branch, rechecking waiting without a new Wait.
        finish = f"""brtrue.s
            br.s
            ldarg.0 this
            ldfld Wire::LateBuffer late
            brfalse.s
            ldarg.0 this
            ldfld Wire::Byte[] input
            ldlen
            brfalse.s
            {stream}
            ldarg.0 this
            call Wire::{MEMORY} get_ReadWindow()
            ldloc.1 {TOKEN} readToken
            callvirt System.IO.Stream::{READY} ReadAsync({MEMORY}, {TOKEN})
            br.s
            ldarg.0 this
            ldfld Wire::LateBuffer late
            {stream}
            ldloc.1 {TOKEN} readToken
            callvirt LateBuffer::{READY} ReadAsync(System.IO.Stream, {TOKEN})
            call System.Runtime.CompilerServices.AsyncHelpers::Int32 Await[Int32]({READY})
            stloc.s System.Int32 #6
            ldarg.0 this
            ldloc.s System.Int32 #6
            stfld Wire::Int32 end"""
        edges = {27: 31, 30: 35, 39: 79, 45: 49, 48: 79, 57: 60, 68: 79,
                 77: 104, 78: 38, 81: 86, 85: 93, 92: 99}
        exit_row = 104
        if (method.slot("WatchedStream watched") != 5 or method.slot("System.Int32 #6") != 6 or
                method.only(f"{MEMORY}::{MEMORY} get_Empty()") != 51):
            raise ValueError("unexpected shared wait or locals")
    elif reload:
        guard = f"brfalse.s\n{stream}"
        reader = f"{stream}\ncastclass WatchedStream"
        edges = {27: 31, 30: 35, 39: 70, 43: 70, 52: 55, 68: 44, 69: 115}
        exit_row = 115
    else:
        reader = "ldloc.3 WatchedStream watched"
        guard = f"stloc.3 WatchedStream watched\n{reader}\nbrfalse.s\n{reader}"
        edges = {27: 31, 30: 35, 39: 69, 45: 69, 53: 56, 67: 46, 68: 114}
        exit_row = 114
    # Start where the waiting slot selects the linked token. No handler or
    # external branch may enter this block past the first instruction.
    rows = method.match(26, f"""ldloc.0 IdleSlots+Slot waiting
        brtrue.s
        ldarg.0 this
        ldfld Wire::{TOKEN} <token>P
        br.s
        ldloc.0 IdleSlots+Slot waiting
        ldarg.0 this
        ldfld Wire::{TOKEN} <token>P
        call IdleSlots+Slot::{TOKEN} Wait({TOKEN})
        stloc.1 {TOKEN} readToken
        ldc 0
        stloc.2 System.Int32 #2
        ldloc.0 IdleSlots+Slot waiting
        brfalse.s
        ldarg.0 this
        ldfld Wire::System.IO.Stream <transport>P
        {transport}
        {guard}
        call {MEMORY}::{MEMORY} get_Empty()
        ldloc.1 {TOKEN} readToken
        callvirt System.IO.Stream::{READY} ReadAsync({MEMORY}, {TOKEN})
        stloc {READY} ready
        ldloca.s {READY} ready
        call {READY}::Boolean get_IsCompleted()
        brtrue.s
        ldarg.0 this
        call Wire::Void ReleaseBuffers()
        ldloc {READY} ready
        call System.Runtime.CompilerServices.AsyncHelpers::Int32 Await[Int32]({READY})
        pop
        {reader}
        ldfld WatchedStream::ReadSide Reader
        ldarg.0 this
        call Wire::{MEMORY} get_ReadWindow()
        ldloc.1 {TOKEN} readToken
        ldarg.0 this
        ldflda Wire::Int32 end
        callvirt {RECEIVE}
        {finish}""")
    # Earlier variants had two locals named ready. Check the actual
    # slot of the store, IsCompleted receiver and await operand.
    slots = {method.raw[r["end"] - 1] if r["name"].endswith(".s") else int(r["name"][-1])
             for r in rows if r["slot"] == f"{READY} ready"}
    if slots != {3 if reload else 4}:
        raise ValueError("different ready locals")
    # Ordinals in Fill. The true branch skips the normal ReadAsync block
    # and joins it at the leave immediately before the cancellation filter.
    if len(method.data["filters"]) != 1 or method.rows[exit_row]["name"] != "leave.s" or (
            method.rows[exit_row]["end"] != method.data["filters"][0]["FilterOffset"]):
        raise ValueError("unexpected Fill exit")
    branches(method, 26, rows, edges)


def branches(method, start, rows, edges):
    for i, row in enumerate(rows, start):
        expected = [method.rows[edges[i]]["start"]] if i in edges else []
        if row["targets"] != expected:
            raise ValueError(f"{method.name} branch at instruction {i}")


def receive(ready, attempt):
    # Three blocks: normal execution, the finally clearing destination,
    # and the Boolean return reached through both leave instructions.
    for m in (ready, attempt):
        if m.data["filters"] or m.data["catches"]:
            raise ValueError("unexpected receive handler")
    if (len(ready.rows) != 29 or ready.slot("System.Exception error") != 0 or
            ready.data["finalizers"] != [dict(TryOffset=21, TryLength=24, HandlerOffset=45, HandlerLength=13)]):
        raise ValueError("ReadReady cleanup")
    ready.match(0, f"""ldarga.s {TOKEN} token
        call {TOKEN}::Void ThrowIfCancellationRequested()
        ldarg.0 this
        call SocketWatch+Side::Boolean Consume()
        pop
        ldarg.0 this
        ldarg.1 {MEMORY} into
        stfld WatchedStream+ReadSide::{MEMORY} destination
        ldarg.0 this
        ldarg.3 System.Int32& count
        ldloca.s System.Exception error
        callvirt SocketWatch+Side::Boolean Try(Int32 ByRef, System.Exception ByRef)
        brtrue.s
        ldc 0
        stloc.1 System.Boolean #1
        leave.s
        ldloc.0 System.Exception error
        brfalse.s
        ldloc.0 System.Exception error
        throw
        ldc 1
        stloc.1 System.Boolean #1
        leave.s""")
    ready.match(23, f"""ldarg.0 this
        ldflda WatchedStream+ReadSide::{MEMORY} destination
        initobj System.Memory`1[[System.Byte, System.Private.CoreLib, Version=11.0.0.0, Culture=neutral, PublicKeyToken=7cec85d7bea7798e]]
        endfinally""")
    ready.match(27, """ldloc.1 System.Boolean #1
        ret""")
    branches(ready, 0, ready.rows, {12: 16, 15: 27, 17: 20, 22: 27})

    # SocketError.WouldBlock = 10035. Only this case returns false.
    status = "System.Net.Sockets.SocketError"
    span = "System.Span`1[System.Byte]"
    if len(attempt.rows) != 38 or attempt.slot(f"{status} status") != 0 or attempt.data["finalizers"]:
        raise ValueError("unexpected Try shape")
    attempt.match(0, f"""ldarg.1 System.Int32& count
        ldarg.0 this
        ldfld SocketWatch+Side::WatchedStream Stream
        ldfld WatchedStream::System.Net.Sockets.Socket Socket
        ldarg.0 this
        ldflda WatchedStream+ReadSide::{MEMORY} destination
        call {MEMORY}::{span} get_Span()
        ldc 0
        ldloca.s {status} status
        callvirt System.Net.Sockets.Socket::Int32 Receive({span}, System.Net.Sockets.SocketFlags, {status} ByRef)
        stind.i4
        ldarg.2 System.Exception& error
        ldnull
        stind.ref
        ldloc.0 {status} status
        ldc 10035
        bne.un.s
        ldarg.0 this
        ldc 0
        stfld WatchedStream+ReadSide::Boolean more
        ldc 0
        ret
        ldloc.0 {status} status
        brfalse.s
        ldarg.2 System.Exception& error
        ldloc.0 {status} status
        call WatchedStream::System.IO.IOException Failed({status})
        stind.ref
        ldarg.0 this
        ldarg.1 System.Int32& count
        ldind.i4
        ldarg.0 this
        ldflda WatchedStream+ReadSide::{MEMORY} destination
        call {MEMORY}::Int32 get_Length()
        ceq
        stfld WatchedStream+ReadSide::Boolean more
        ldc 1
        ret""")
    branches(attempt, 0, attempt.rows, {16: 22, 23: 28})


def redirect(method, source, target, verify):
    # Alter a decoded edge only. Require rejection at that exact branch.
    row = method.rows[source]
    original = row["targets"]
    row["targets"] = [method.rows[target]["start"]]
    try:
        verify()
    except ValueError as error:
        if str(error) != f"{method.name} branch at instruction {source}":
            raise
        print(f"Rejected {method.name} edge at IL {row['start']} redirected to {row['targets'][0]}")
    else:
        raise ValueError("redirected edge escaped")
    finally:
        row["targets"] = original


def replay(root, reload, common=False):
    key = "scratch/jit/Http11.dll"
    with (root / "trials.jsonl").open() as stream:
        expected = json.loads(next(stream))[key]
    dll = root / key
    if sha256(dll.read_bytes()).hexdigest() != expected:
        raise ValueError("library differs from measured input")
    with TemporaryDirectory() as tmp:
        reader = inspector(Path(tmp))
        method, ready, attempt = (Body(dll, "read-path", name, inspect=reader)
                                  for name in ("Fill", "ReadReady", "Try"))
    method.name, ready.name, attempt.name = "Fill", "ReadReady", "Try"
    check(method, reload, common)
    receive(ready, attempt)
    print("ReadReady clears its destination and Try returns false on WouldBlock")
    if sha256(dll.read_bytes()).hexdigest() != expected:
        raise ValueError("library changed during inspection")
    print("Fill retries the empty read with the same token", expected)

    # Keep the same instructions and calls. Redirect the retry edge
    # to the ordinary stream path that permits a pending positive read.
    def verify_fill():
        check(method, reload, common)

    if common:
        redirect(method, 78, 79, verify_fill)
        # The portable arm must share the wait and then take ordinary input.
        redirect(method, 45, 79, verify_fill)
        redirect(method, 68, 104, verify_fill)
    else:
        retry = method.only(RECEIVE) + 1
        redirect(method, retry, retry + 2, verify_fill)
    # Make even a successful receive take the WouldBlock return path.
    redirect(attempt, 16, 17, lambda: receive(ready, attempt))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    variants = parser.add_mutually_exclusive_group()
    variants.add_argument("--common", action="store_true", help="check the shared empty wait variant")
    variants.add_argument("--reload", action="store_true", help="check the stream field reload variant")
    args = parser.parse_args()
    replay(args.root.resolve(), args.reload, args.common)
