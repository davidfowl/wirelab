"""Check the JIT assemblies' direct calls, normal loop edges and cleanup regions.

Trust the inspector, runtime awaits and CLI leave/finally semantics. This does
not establish exception equivalence or what Reserve and Release do internally.
"""
import os
from pathlib import Path
from shutil import copy
import subprocess
import sys
from tempfile import TemporaryDirectory

from verification import request_line
from verification.body import Body
from ..proof import inspector, quota, require, targets


def session(loop, reserve, guard):
    used = "System.UInt32 used"
    reservation = "ServerApplication+Reservation reservation"
    require(len(loop.rows) == guard + 8 and loop.writes(used) == [1, 174], "counter writes")
    loop.match(0, "ldc 0\nstloc System.UInt32 used\nbr")
    loop.match(121, "ldloc System.UInt32 used\ncall Quota::Boolean AllowReuse(UInt32)")
    loop.match(172, "ldloc System.UInt32 used\ncall Quota::UInt32 Debit(UInt32)\nstloc System.UInt32 used")
    loop.match(guard, """ldarg this
        ldflda Wire::System.Threading.CancellationToken draining
        call System.Threading.CancellationToken::Boolean get_IsCancellationRequested()
        brtrue.s
        ldloc System.UInt32 used
        call Quota::Boolean Admit(UInt32)
        brtrue""")
    loop.match(guard + 7, "ret")
    require([i for i, row in enumerate(loop.rows) if (row["symbol"] or "").startswith("Quota::")]
            == [122, 173, guard + 5], "extra quota call")
    require(targets(loop, 2) == [guard] and targets(loop, guard + 3) == [guard + 7]
            and targets(loop, guard + 6) == [3], "loop guard")
    release = "ServerApplication+Reservation::Void Release(System.Threading.Tasks.Task)"
    require(loop.only("ServerApplication::Reservation Reserve(Wire, Int32)") == reserve
            and loop.writes(reservation) == [5, reserve + 1, guard - 8]
            and loop.only(release) == guard - 5, "reservation sites")
    loop.match(5, f"ldloca {reservation}\ninitobj ServerApplication+Reservation")
    loop.match(reserve, f"callvirt ServerApplication::Reservation Reserve(Wire, Int32)\nstloc {reservation}")
    loop.match(guard - 10, f"""ldloca Wire+HeaderScratch fields
        call Wire+HeaderScratch::Void Clear()
        ldloca {reservation}
        ldarg this
        ldfld Wire::System.Threading.Tasks.Task PendingApplication
        call {release}
        ldarg this
        ldnull
        stfld Wire::System.Threading.Tasks.Task PendingApplication
        endfinally""")
    start, cleanup, end = (loop.rows[i]["start"] for i in (9, guard - 10, guard))
    require(dict(TryOffset=start, TryLength=cleanup - start, HandlerOffset=cleanup,
                 HandlerLength=end - cleanup) in loop.data["finalizers"], "outer finally")


def continuation(loop):
    # The selected helper receives the same request head and the debited
    # counter. No branch may enter between reserving and awaiting it.
    loop.closed(loop.rows[691]["start"], loop.rows[708]["end"])
    loop.match(693, """ldarg this
        ldloc ServerApplication app
        ldloc RequestHead head
        ldloc Http11.HttpField[] headers
        ldarg System.Threading.CancellationTokenSource timeout
        ldloc BodyHandling handling
        ldloc Mode mode
        ldloc System.Int32 length
        ldloc System.Boolean sendContinue
        ldloc System.Boolean allowed
        ldloc System.UInt32 used
        call Wire::System.Threading.Tasks.ValueTask`1[System.Boolean] FinishExchange(ServerApplication, RequestHead, Http11.HttpField[], System.Threading.CancellationTokenSource, BodyHandling, Mode, Int32, Boolean, Boolean, UInt32)
        await System.Threading.Tasks.ValueTask`1[System.Boolean]
        brtrue.s
        leave
        leave.s""")
    require([targets(loop, i) for i in (706, 707, 708)] == [[708], [776], [713]], "finish branches")
    # Follow ordinary paths from one admitted iteration. Assume successful
    # cleanup on leave. At the await branch only the taken edge records true.
    pending, seen = [(3, 0, False)], set()
    while pending:
        i, debits, finished = pending.pop()
        if (i, debits, finished) in seen:
            continue
        seen.add((i, debits, finished))
        if i == 769:
            require(finished, "unchecked continuation")
            continue
        debits += i == 174
        require(debits <= 1 and (i != 704 or debits == 1), "debit before helper")
        edges, flow = targets(loop, i), loop.rows[i]["flow"]
        if flow in ("Call", "Next", "Meta", "Cond_Branch"):
            edges.append(i + 1)
        else:
            require(flow in ("Branch", "Throw", "Return"), "unexpected flow")
        pending.extend((j, debits, finished or (i == 706 and j == 708)) for j in edges)
    require((769, 1, True) in seen, "no continuation")


def helper(body):
    require(not any((row["symbol"] or "").startswith(("Quota::", "ServerApplication+Reservation::",
                    "ServerApplication::Reservation Reserve(")) for row in body.rows), "helper ownership")
    body.match(247, """await System.Threading.Tasks.Task`1[System.Boolean]
        brfalse.s
        ldarga.s RequestHead head
        call RequestHead::Boolean get_Close()
        ldc 0
        ceq
        br.s
        ldc 0
        stloc System.Boolean #8
        leave.s""")
    body.match(286, "ldc 0\nstloc System.Boolean #8\nleave.s")
    body.match(289, "ldloc System.Boolean #8\nret")
    require([i for i, row in enumerate(body.rows) if row["name"] == "ret"] == [290] and
            [i for i in range(len(body.rows)) if 289 in targets(body, i)] == [256, 288] and
            body.rows[289]["start"] not in body.roots and body.writes("System.Boolean #8") == [255, 287] and
            [targets(body, i) for i in (248, 253, 256, 288)] == [[254], [255], [289], [289]],
            "helper return")


def verify(root, work):
    tool = inspector(work)
    # Extend only the temporary inspector's list of named async methods.
    source = work / "inspect/Program.cs"
    source.write_text(source.read_text().replace('"ExchangeStep"', '"FinishExchange"'))
    subprocess.run(["dotnet", "build", source.parent, "-c", "Release", "--disable-build-servers",
                    "-v:q", "-o", tool.parent], check=True)
    stock, split = (root / arm / "jit/Http11.dll" for arm in ("stock", "scratch"))
    data = quota(tool, stock)
    require(data == quota(tool, split), "different quota bytes")
    for dll, reserve, guard in ((stock, 690, 1009), (split, 691, 769)):
        loop = Body(dll, inspect=tool)
        request_line.check_caller(Body(dll, "ParseRequestLine", inspect=tool).data, loop)
        session(loop, reserve, guard)
        if dll == split:
            helper(Body(dll, "FinishExchange", inspect=tool))
            continuation(loop)
            loop.rows[706]["name"] = "brfalse.s"
            try:
                continuation(loop)
            except ValueError as error:
                require("expected brtrue.s" in str(error), "unexpected control failure")
            else:
                raise ValueError("inverted continuation accepted")
    print("Session projections, quota sites, FinishExchange and outer finally matched. Inverted branch rejected.")
    (work / "QuotaBytes.lean").write_text(data)
    for name in ("Policy", "Cycle", "QuotaBytes", "Quota"):
        if name != "QuotaBytes":
            copy(Path("lean") / (name + ".lean"), work)
        subprocess.run(["lean", "-DwarningAsError=true", "-o", name + ".olean", name + ".lean"],
                       cwd=work, env=dict(os.environ, LEAN_PATH=str(work)), check=True, timeout=90)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        verify(Path(sys.argv[1]).resolve(), Path(tmp))
