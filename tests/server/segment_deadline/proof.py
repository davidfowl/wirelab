"""Connect the post-send Blood IR branch to the independent segment rule."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from tests.server.hints.ir import read_export

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CHECKS = ROOT / "tests/library/blood"
LAST = "  call fastcc void @blood$wire_wire.transmit_prefix_"


def decode(body):
    # Require the same clock operation and environment as the entry check.
    clocks = re.findall(r" = (call fastcc i64 @blood\$[^\n]+)", body)
    cancel = re.findall(r" = (call fastcc i1 @blood\$std\.tasks\.scope_cancelled\$[0-9a-f]+\(\))", body)
    if (len(clocks) != 2 or clocks[0] != clocks[1] or len(cancel) != 2 or cancel[0] != cancel[1]
            or body.count(LAST) != 3):
        raise ValueError("expected two clock and stop samples and three send sites")
    for pointer in (125, 126, 127):
        address = f"  %areg_{pointer} = getelementptr inbounds i8, ptr %__sret, i64 0"
        if body.splitlines().count(address) != 1:
            raise ValueError("return has a different destination")
    # Pin the transfer's result tag, both refusal returns, the optional
    # length debit and the success return. The send operands are not proved.
    text = body[body.rindex(LAST):]
    line = text.splitlines()[0]
    if not re.fullmatch(re.escape(LAST) + r"[a-f0-9]+\$[a-f0-9]+\(ptr sret\(%E_R_t_[a-f0-9]+\)"
                        r" align 8 %areg_122, ptr %arg_0, [^\n]+\)", line):
        raise ValueError("last send result")
    expected = (HERE / "guard.template").read_text().rstrip().replace("SEND", line.strip()[len("call fastcc void "):])
    expected = expected.replace("CLOCK", clocks[1]).replace("CANCEL", cancel[1])
    pattern = re.escape(expected).replace("TAG", r"(?P<tag>%r_\d+)", 1).replace("TAG", r"(?P=tag)")
    pattern = pattern.replace("COUNT", r"%slot_\d+").replace("PRED", r"(?P<op>uge|ugt)")
    for key, prefix in (("OPTION", "%slot_"), ("LEFT", "%slot_"), ("PRESENT", "%r_"), ("VALUE", "%r_")):
        pieces = pattern.split(key)
        pattern = pieces[0] + f"(?P<{key}>{prefix}[0-9]+)" + f"(?P={key})".join(pieces[1:])
    pattern = pattern.replace("SITE", "[a-f0-9]+_[0-9]+")
    match = re.fullmatch(pattern, text)
    if not match or match["OPTION"] == match["LEFT"]:
        raise ValueError("unexpected post-send control flow")
    return match["op"]


def extract(ir):
    modules = read_export(ir, "checks.main")
    bodies = [b for source in modules.values() for b in re.findall(
        r"^define [^\n]*@blood\$wire_wire\.write_segment_[a-f0-9]+\$[a-f0-9]+\(.*?^}", source, re.M | re.S)]
    declared = sum(len(re.findall(r"^define [^\n]*@blood\$wire_wire\.write_segment_", text, re.M))
                   for text in modules.values())
    if len(bodies) != declared:
        raise ValueError("unrecognized segment specialization")
    if not bodies or not all(any(clock in b for b in bodies) for clock in ("ResponseClock_", "Clock.Live_")):
        raise ValueError("missing live or scripted writer")
    [op] = {decode(b) for b in bodies}
    for old, new in (("br label %bb_41", "br label %bb_50"),
                     ("label %bb_47, label %bb_48", "label %bb_48, label %bb_47"),
                     ("%r_80, %r_81", "%r_81, %r_80"),
                     ("%bz8_67 = zext i1 true", "%bz8_67 = zext i1 false"),
                     ("i64 %r_96, i64 %arg_2_len", "i64 %r_96, i64 0")):
        try:
            decode(bodies[0].replace(old, new))
        except ValueError:
            continue
        raise ValueError("accepted changed branch " + new)
    [changed] = {decode(b.replace("icmp uge i64 %r_80,", "icmp ugt i64 %r_80,")) for b in bodies}
    print(len(bodies), "writer definitions including live and scripted clocks")
    return op, changed


def prove(work, predicate, negative):
    # UGE takes the refusal edge on equality. UGT leaves equality live.
    test = {"uge": "w.finish < d", "ugt": "w.finish ≤ d"}[predicate]
    path = work / "Branch.lean"
    path.write_text((HERE / "Segment.lean").read_text() + f"""
open Segment
theorem linked (d : Nat) (s : State) (w : Write)
    (start : entry d s w = true) (nonempty : w.bytes ≠ 0) (sent : w.sent = true) :
    (decide ({test}) && !w.cancelledAfter) = accepted d s w := by
  simp [accepted, start, nonempty, sent]
#print axioms linked
""")
    result = subprocess.run(["lean", path], capture_output=True, text=True, timeout=90)
    if negative:
        if result.returncode != 1 or "unsolved goals" not in result.stdout or "sorryAx" not in result.stdout:
            raise ValueError(result.stdout + result.stderr)
        print("Lean rejected the strict-greater refusal branch")
    elif result.returncode or "sorryAx" in result.stdout:
        raise ValueError(result.stdout + result.stderr)
    else:
        print(result.stdout.splitlines()[-1])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        if sys.argv[1:]:
            ir = Path(sys.argv[1])
        else:
            ir = work / "ir"
            subprocess.run(["blood", "build", "--emit", "ir", "-o", ir], cwd=CHECKS, check=True, timeout=300)
        original, altered = extract(ir)
        prove(work, original, False)
        prove(work, altered, True)
