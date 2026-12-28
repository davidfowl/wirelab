"""Check the normal Wire.Fill receive path in the two managed compiler inputs."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

from verification.body import Body, VALUE_TASK
from ...first_fill.checked.bridge import local, require

TOKEN = "System.Threading.CancellationToken"
MEMORY = "System.Memory`1[System.Byte]"
TASK = VALUE_TASK + "`1[System.Int32]"
STREAM = "Wire::System.IO.Stream <transport>P"
READ = f"System.IO.Stream::{TASK} ReadAsync({MEMORY}, {TOKEN})"


def check(fill, shipping):
    # Start at the try after selection of waiting and readToken. The checks
    # below are conditional on those inputs and on successful awaits.
    region, = fill.data["filters"]
    i = fill.by_pc[region["TryOffset"]]
    require(fill.data["locals"][:2] == ["IdleSlots+Slot", TOKEN], "waiting and readToken")
    types = """stloc.3
        ldloc.3
        isinst System.Net.Sockets.NetworkStream
        brtrue.s
        ldloc.3
        isinst WatchedStream""" if shipping else "isinst System.Net.Sockets.NetworkStream"
    guard = fill.match(i, f"""ldloc.0
        brfalse.s
        ldarg.0
        ldfld {STREAM}
        {types}
        brfalse.s""")
    i += len(guard)
    probe = fill.match(i, f"""ldarg.0
        ldfld {STREAM}
        call {MEMORY}::{MEMORY} get_Empty()
        ldloc.1
        callvirt {READ}
        stloc
        ldloca
        call {TASK}::Boolean get_IsCompleted()
        brtrue.s
        ldarg.0
        call Wire::Void ReleaseBuffers()
        ldloc
        await {TASK}
        pop""")
    # The listener has no client-side LateBuffer. Check both arms through
    # the common await and end store. We trust the ReadWindow getter here.
    read = fill.match(i + len(probe), f"""ldarg.0
        ldfld Wire::LateBuffer late
        brfalse.s
        ldarg.0
        ldfld Wire::Byte[] input
        ldlen
        brfalse.s
        ldarg.0
        ldfld {STREAM}
        ldarg.0
        call Wire::{MEMORY} get_ReadWindow()
        ldloc.1
        callvirt {READ}
        br.s
        ldarg.0
        ldfld Wire::LateBuffer late
        ldarg.0
        ldfld {STREAM}
        ldloc.1
        callvirt LateBuffer::{TASK} ReadAsync(System.IO.Stream, {TOKEN})
        await {TASK}
        stloc
        ldarg.0
        ldloc
        stfld Wire::Int32 end
        leave.s""")
    fill.closed(guard[0]["start"], read[-1]["end"])
    require(read[-1]["end"] == region["FilterOffset"] and
            read[-1]["targets"] == [region["HandlerOffset"] + region["HandlerLength"]], "normal exit")
    ready = 4 if shipping else 3
    require(all(local(fill, probe[j]) == ready for j in (5, 6, 11)), "readiness task")
    require(all(local(fill, read[j]) == ready + 1 for j in (21, 23)), "payload count")

    def edge(branch, target):
        require(branch["targets"] == [target["start"]], f"unexpected branch at {branch['start']}")

    edge(guard[1], read[0])    # no idle slot
    edge(guard[-1], read[0])   # neither supported transport
    if shipping:
        edge(guard[-4], probe[0])  # NetworkStream skips the WatchedStream test
    edge(probe[8], probe[11])  # completed task skips release, never skips await
    edge(read[2], read[7])     # no LateBuffer
    edge(read[6], read[14])    # LateBuffer and no input
    edge(read[13], read[20])   # normal read joins the common await
    return probe[8]["start"]


def replay(folder):
    with (folder / "trials.jsonl").open() as trials:
        pins = json.loads(trials.readline())
    for name in ("direct", "shipping"):
        key = f"{name}/jit/Http11.dll"
        dll = folder / key
        require(sha256(dll.read_bytes()).hexdigest() == pins[key], f"changed {key}")
        fill = Body(dll, "read-path", "Fill")
        shipping = name == "shipping"
        skip = check(fill, shipping)
        # Challenge the classifier with the real opposite arm and with one
        # changed edge in a copy of the inspection, never the measured DLL.
        changed = deepcopy(fill)
        branch = changed.rows[changed.by_pc[skip]]
        branch["targets"] = [branch["end"]]
        for candidate, expected in ((fill, not shipping), (changed, shipping)):
            try:
                check(candidate, expected)
            except ValueError:
                continue
            raise ValueError("swapped guard or redirected release branch escaped")
        print(name, "empty read on", "NetworkStream + WatchedStream" if shipping else "NetworkStream",
              "when waiting, release on pending, both controls rejected")


if __name__ == "__main__":
    replay(Path(sys.argv[1]).resolve())
