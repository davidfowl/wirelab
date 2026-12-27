"""Recognize the split Session from the quota edge to the awaited exchange and back."""
from verification.body import Body, VALUE_TASK, write
from verification.eof_path import _typed
from verification.head_path import MEMORY, READ, callers, translation

from ..link import FILL, FILL_BLOCK, NEXT, TRANSFER

REG = "System.Threading.CancellationTokenRegistration"
NULLABLE = "System.Nullable`1[System.UInt32]"
CLOCK = "System.Threading.CancellationTokenSource"
TOKEN = "System.Threading.CancellationToken"


def handoff(session):
    # The reader supplies names with a PDB and typed slot numbers without it.
    # Match the complete control flow. The compiler-generated shutdown
    # delegate is opaque here. Its cache field is shared by both branches.
    r = session.rows
    if len(r) != 92:
        raise ValueError("unexpected Session instruction count")
    used, wake, flag, saved, ex, rejection, result = (
        _typed(r[i], kind) for i, kind in ((1, "System.UInt32"), (3, REG), (6, "System.Int32"),
        (30, "System.Object"), (39, "System.Exception"), (59, "Wire+Rejection"), (76, NULLABLE)))
    session.match(0, f"""ldc 0
        stloc {used}
        br""")
    session.match(3, f"""ldloca {wake}
        initobj {REG}
        ldc 0
        stloc {flag}
        ldarg this
        ldflda Wire::{TOKEN} draining
        ldsfld
        dup
        brtrue.s
        pop
        ldsfld
        ldftn
        newobj System.Action`1[System.Object]::Void .ctor(System.Object, IntPtr)
        dup
        stsfld
        ldarg {CLOCK} timeout
        call {TOKEN}::{REG} UnsafeRegister(System.Action`1[System.Object], System.Object)
        stloc {wake}
        ldarg {CLOCK} timeout
        ldarg this
        ldfld Wire::Http11.ServerOptions options
        callvirt Http11.ServerOptions::System.TimeSpan get_HeaderTimeout()
        callvirt {CLOCK}::Void CancelAfter(System.TimeSpan)
        {FILL_BLOCK}
        leave.s""")
    if r[9]["symbol"] != r[17]["symbol"] or session.only(FILL) != 27:
        raise ValueError("unexpected registration or prefetch")

    # Successful Fill skips the catch. The failure path disposes wake
    # and rethrows EOF. Only invalid data and explicit rejection write.
    session.match(30, f"""stloc {saved}
        ldc 1
        stloc {flag}
        leave.s""")
    session.match(34, f"""ldloc {flag}
        ldc 1
        bne.un.s
        ldloc {saved}
        castclass System.Exception
        stloc {ex}
        ldloca {wake}
        call {REG}::Void Dispose()
        ldloc {ex}
        isinst System.IO.InvalidDataException
        brtrue.s
        ldloc {ex}
        isinst Wire+Rejection
        brtrue.s
        ldloc {saved}
        isinst System.Exception
        dup
        brtrue.s
        ldloc {saved}
        throw
        call System.Runtime.ExceptionServices.ExceptionDispatchInfo::System.Runtime.ExceptionServices.ExceptionDispatchInfo Capture(System.Exception)
        callvirt System.Runtime.ExceptionServices.ExceptionDispatchInfo::Void Throw()
        ldarg this
        ldloc {ex}
        isinst Wire+Rejection
        stloc {rejection}
        ldloc {rejection}
        brtrue.s
        ldc 400
        br.s
        ldloc {rejection}
        callvirt Wire+Rejection::Int32 get_Status()
        call Wire::{VALUE_TASK} WriteError(Int32)
        await {VALUE_TASK}
        ret""")
    if r[79]["name"] != "brtrue.s":
        raise ValueError("unexpected nullable return branch")
    session.match(69, f"""ldarg this
        ldarg {CLOCK} timeout
        ldarg System.Func`1[ServerApplication] createApplication
        ldloc {used}
        ldloc {wake}
        call {TRANSFER}
        await {NEXT}
        stloc {result}
        ldloca {result}
        call {NULLABLE}::Boolean get_HasValue()
        brtrue.s
        ret
        ldloca {result}
        call {NULLABLE}::UInt32 get_Value()
        stloc {used}""")
    session.match(84, f"""ldarg this
        ldflda Wire::{TOKEN} draining
        call {TOKEN}::Boolean get_IsCancellationRequested()
        brtrue.s
        ldloc {used}
        call Quota::Boolean Admit(UInt32)
        brtrue
        ret""")
    # Every jump must target the correct instruction, including the nullable
    # exit, the registration cache hit and the two leaves into the selector.
    edges = {2: 84, 11: 18, 29: 34, 33: 34, 36: 69, 44: 56, 47: 56,
             51: 54, 61: 64, 63: 66, 79: 81, 87: 91, 90: 3}
    if any(row["targets"] != ([r[edges[i]]["start"]] if i in edges else [])
           for i, row in enumerate(r)):
        raise ValueError("unexpected Session branch")
    region = dict(TryOffset=r[7]["start"], TryLength=r[30]["start"] - r[7]["start"],
                  HandlerOffset=r[30]["start"], HandlerLength=r[34]["start"] - r[30]["start"],
                  type="System.Exception")
    if session.data["catches"] != [region] or session.data["filters"] or session.data["finalizers"]:
        raise ValueError("unexpected Fill handler")


def extract(dll, output):
    session = Body(dll)
    handoff(session)
    process = Body(dll, "ProcessRequest")
    line = Body(dll, "RequestLine")
    if process.rows[0]["name"] != "ldc.i4.0":
        raise ValueError("unexpected committed initialization")
    start, retry, field = [i for i, row in enumerate(process.rows) if row["symbol"] == READ]
    refill = any(row["symbol"] == FILL for row in process.rows)
    if start != 12 or (refill and not start < process.only(FILL) < retry):
        raise ValueError("unexpected initial or retry read")
    # Require the one update of the incoming counter to be the result
    # of Debit, after the reuse check and before reading fields.
    reuse = process.only("Quota::Boolean AllowReuse(UInt32)")
    debit = process.only("Quota::UInt32 Debit(UInt32)")
    if not (retry < reuse < debit < field and process.writes("System.UInt32 used") == [debit + 1]):
        raise ValueError("unexpected use of the request counter")
    process.match(reuse - 1, "ldarg System.UInt32 used\ncall Quota::Boolean AllowReuse(UInt32)")
    process.match(debit - 1, """ldarg System.UInt32 used
        call Quota::UInt32 Debit(UInt32)
        starg.s System.UInt32 used""")
    args = callers(process, refill=refill, line_slot=process.rows[start + 2]["slot"])
    # The field loop has no prefetch. Its EOF belongs inside LineBytes.
    if any(row["symbol"] == FILL for row in line.rows):
        raise ValueError("unexpected Fill inside RequestLine")
    block = line.match(0, f"""ldarg this
        call Wire::{VALUE_TASK}`1[{MEMORY}] LineBytes()
        await {VALUE_TASK}`1[{MEMORY}]
        stloc
        leave.s""")
    wrap = translation(line, block, exception_slot=line.rows[5]["slot"])
    before = session.rows
    write(output, "SplitBytes", dict(
        reset=process.code(0, process.rows[1]["end"]),
        startArg=args[0], retryArg=args[1], fieldArg=args[2],
        entry=session.code(before[26]["start"], before[28]["end"]),
        retry=process.code(process.rows[start + 6]["start"], process.rows[retry - 2]["start"]),
        fillToken=session.token(27, FILL),
        awaitToken=session.token(28, before[28]["symbol"]), **wrap))
