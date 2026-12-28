"""Check the idle return in .NET 11 Release IL, then replay the original head proofs."""
from pathlib import Path
from shutil import copy
import subprocess
import sys
from tempfile import TemporaryDirectory

from verification import body, eof_path, head_path, head_reads
from ....checked.bridge import mapped_regions, pc, require
from ....checked.prove import prove
from ..report import base
from .run import artifacts

HERE = Path(__file__).parent
CORE = f"Wire::{body.VALUE_TASK} FillCore(Boolean)"


def inspector(path):
    # Give an isolated copy of the reader exactly one more method selector.
    src = body.INSPECT.parents[3]
    for name in ("Inspect.csproj", "BufferedLine.cs"):
        copy(src / name, path)
    program = (src / "Program.cs").read_text()
    end = 'or "Fill", _];'
    require(program.count(end) == 1, "inspector selector")
    (path / "Program.cs").write_text(program.replace(end, 'or "Fill" or "FillCore", _];'))
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=path, check=True)
    return path / "bin/Release/net11.0/Inspect.dll"


def remainder(old, new, start, stop, extra):
    """Outside one replacement, compare resolved operands and all relocated edges."""
    def move(i):
        require(i == start or not start < i < stop, "edge into replacement")
        return i if i < stop else i + extra

    require(len(new.rows) == len(old.rows) + extra and old.data["locals"] == new.data["locals"],
            "instruction count or locals")
    regions = mapped_regions(old, new, move)
    require(all(new.data[k] == v for k, v in regions.items()), "exception regions")
    require({pc(new, move(old.by_pc[r])) for r in old.roots} == new.roots, "roots")
    for i, a in enumerate(old.rows):
        if start <= i < stop:
            continue
        b = new.rows[move(i)]
        symbol = a["symbol"]
        if start == 30 and i in (13, 18, 21):
            # The additional method increments the compiler-generated
            # Session cancellation callback and delegate cache ordinal.
            require(symbol.startswith("Wire+<>c::") and symbol.count("__152_0") == 1, "callback")
            symbol = symbol.replace("__152_0", "__153_0")
        require((a["name"], a["flow"], symbol, a["slot"]) ==
                (b["name"], b["flow"], b["symbol"], b["slot"]), f"instruction {i}")
        require([pc(new, move(old.by_pc[t])) for t in a["targets"]] == b["targets"], f"edges {i}")
        if symbol is None and not a["targets"]:
            require(old.raw[a["start"]:a["end"]] == new.raw[b["start"]:b["end"]], f"operand {i}")


def check(stock, idle, fill, core, wrapper):
    # The wrapper is synchronous. Required reads cannot opt into idle EOF.
    require(len(wrapper.rows) == 4 and wrapper.roots == {0}, "wrapper shape")
    wrapper.match(0, f"""ldarg.0 this
        ldc 0
        call {CORE}
        ret""")
    # Same early return on an unread suffix. The usual cursor invariant
    # 0 <= pos <= end ensures this path never looks like a zero result.
    pre = core.match(0, """ldarg.0 this
        ldfld Wire::Int32 pos
        ldarg.0 this
        ldfld Wire::Int32 end
        bge.s
        ldarg.0 this
        call Wire::Void Arrive()
        ret""")
    require(pre[4]["targets"] == [pc(core, 8)], "buffered input")
    # The new six instructions are between the last zero test and throw.
    remainder(fill, core, 187, 187, 6)
    tail = core.match(184, """ldarg.0 this
        ldfld Wire::Int32 end
        brtrue.s
        ldarg.1 System.Boolean allowIdleEof
        brfalse.s
        ldarg.0 this
        ldfld Wire::Boolean active
        brtrue.s
        ret
        newobj System.IO.EndOfStreamException::Void .ctor()
        throw
        ldarg.0 this
        call Wire::Void Arrive()
        ret""")
    for branch, dest in ((2, 11), (4, 9), (7, 9)):
        require(tail[branch]["targets"] == [tail[dest]["start"]], "wrong EOF guard")
    require([i for i, r in enumerate(core.rows) if r["name"] == "ret"] == [7, 192, 197], "reader exit")
    stock.match(30, head_path.FILL)
    remainder(stock, idle, 30, 33, 5)
    wait = idle.match(30, f"""ldarg.0 this
        ldc 1
        call {CORE}
        await {body.VALUE_TASK}
        ldarg.0 this
        ldfld Wire::Int32 end
        brtrue.s
        leave""")
    require(wait[6]["targets"] == [pc(idle, 38)] and
            wait[7]["targets"] == [idle.rows[-1]["start"]] and idle.rows[-1]["name"] == "ret",
            "idle close must exit, positive input must continue")
    require(head_path.waits(stock) == [True, True, False] and
            head_path.waits(idle) == [False, True, False], "unexpected direct waits")


def methods(root, reader):
    a, b = (root / arm / "jit/Http11.dll" for arm in ("stock", "idle"))
    return (body.Body(a), body.Body(b), body.Body(a, "read-path", "Fill"),
            body.Body(b, "read-path", "FillCore", inspect=reader), body.Body(b, "read-path", "Fill"))


def replay(root):
    pins, _ = base.read(root / "trials.jsonl")
    require(artifacts(root) == pins, "capture and checked binaries differ")
    with TemporaryDirectory() as tmp:
        compiled = methods(root, inspector(Path(tmp)))
        check(*compiled)
        stock, idle, *_ = compiled
        a, b = (root / arm / "jit/Http11.dll" for arm in ("stock", "idle"))
        # Compare all generated head inputs. Reuse the stock graph only
        # after checking the replacement and all surrounding instructions.
        with TemporaryDirectory() as folder:
            work = Path(folder)
            head = work / "HeadBytes.lean"
            direct = Path(tmp) / head.name
            head_path.extract(body.INSPECT, a, head)
            head_path.extract(body.INSPECT, b, direct)
            flag = "def startWaits : Bool := true"
            require(head.read_text().count(flag) == 1 and
                    head.read_text().replace(flag, "def startWaits : Bool := false") == direct.read_text(),
                    "head input changed")
            head_reads.write_session(stock, head_reads.line_limit(b), work / "SessionPaths.lean")
            eof_path._extract(idle, work / "EOFBytes.lean")
            subprocess.run(["lean", "-DwarningAsError=true", HERE / "IdleEOF.lean"], check=True)
            prove(b, work)
    require(artifacts(root) == pins, "binaries changed during replay")


if __name__ == "__main__":
    replay(Path(sys.argv[1]).resolve())
