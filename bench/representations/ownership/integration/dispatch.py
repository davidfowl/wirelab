"""Check the two normal completion paths in compiled runtime-async Wire.Session."""
import argparse
from pathlib import Path

from verification.body import Body, TASK


def reachable(graph, starts, omit=None):
    todo = list(starts)
    seen = set()
    while todo:
        pc = todo.pop()
        if pc != omit and pc not in seen:
            seen.add(pc)
            todo.extend(graph[pc])
    return seen


def require_guard(graph, starts, gate, calls):
    if calls.intersection(reachable(graph, starts, gate)):
        raise ValueError("dispatch reachable without the completion guard")


def check(body):
    advance = body.only("Wire::Void AdvancePayload(Int32)", "call")
    direct = body.match(advance - 6, """
        ldarg this
        ldloc Mode mode
        ldloc System.Int32 length
        call Wire::Void BeginPayload(Mode, Int32)
        ldarg this
        ldloc System.Int32 length
        call Wire::Void AdvancePayload(Int32)
        ldarg this
        ldfld Wire::Http11.HttpField[] payloadEnd
        stloc Http11.HttpField[] trailers
    """)
    pump = body.only(f"Wire::{TASK}`1[Http11.HttpField[]] Pump(Mode, Int32, BodyBuffer, System.IO.Stream)")
    pumped = body.match(pump + 1, f"""
        await {TASK}`1[Http11.HttpField[]]
        stloc Http11.HttpField[] trailers
    """)
    branch = body.rows[advance + 4]
    leave = body.rows[pump + 3]
    if (branch["name"] not in ("br", "br.s") or branch["targets"] != [leave["start"]]
            or leave["name"] not in ("leave", "leave.s")):
        raise ValueError("expected a shared exit after saving trailers")
    [start] = leave["targets"]
    guard = body.match(body.by_pc[start], """
        ldarg this
        ldflda Wire::System.Threading.CancellationToken <token>P
        call System.Threading.CancellationToken::Void ThrowIfCancellationRequested()
        ldarg this
        call Wire::Void CheckBodyClock()
    """)

    result = f"{TASK}`1[System.Boolean]"
    params = "Wire, RequestHead, Http11.HttpField[], BodyBuffer, Http11.HttpField[], System.Threading.CancellationTokenSource"
    regular = body.only(f"ServerApplication::{result} RespondAsync({params})", "callvirt")
    borrow = body.only(f"HandlerApplication::{result} RespondCore({params}, System.ReadOnlyMemory`1[System.Byte])",
                       "callvirt")
    [wait] = body.match(borrow + 1, f"await {result}")
    to_wait = body.rows[regular + 1]
    if to_wait["name"] not in ("br", "br.s") or to_wait["targets"] != [wait["start"]]:
        raise ValueError("expected both response tasks to reach one await")

    # Model normal successors. Treat every handler entry as an independent root.
    graph = {row["start"]: set(row["targets"]) for row in body.rows}
    for row in body.rows:
        if row["flow"] not in ("Throw", "Return", "Branch"):
            graph[row["start"]].add(row["end"])
    calls = {body.rows[regular]["start"], body.rows[borrow]["start"], wait["start"]}
    sources = {direct[0]["start"], pumped[0]["start"]}
    if not (calls | sources | {start}) <= reachable(graph, body.roots):
        raise ValueError("unreachable completion or dispatch")
    for index in (2, 4):
        gate = guard[index]["start"]
        require_guard(graph, body.roots | sources, gate, calls)
        # Negative control on a copy of the decoded graph, never on the assembly.
        altered = {**graph, guard[index - 1]["start"]: {guard[index]["end"]}}
        try:
            require_guard(altered, body.roots | sources, gate, calls)
        except ValueError:
            continue
        raise ValueError("missed a skipped guard call")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("assemblies", type=Path, nargs="+")
    cli.add_argument("--inspect", type=Path)
    args = cli.parse_args()
    for assembly in args.assemblies:
        check(Body(assembly, inspect=args.inspect))
        print(assembly.name, "completion guards, shared await and two graph controls passed")
