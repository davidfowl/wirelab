"""Check the native outcome adapter's request-head reader and replay its clock traces.

This is a static call-site check for the x86-64 build. It does not infer which
connection ran, when its thread was scheduled, or whether a syscall succeeded.
The Lean result covers the socket refill on a successful read (evidence/REFILL.md).
"""
import argparse
from hashlib import sha256
from pathlib import Path
import re
from runpy import run_path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification import refill
from verification.clock_contract import translate
from verification.refill import require

WORKER = "http11::shutdown::impl-Worker::run"
ACCEPT = "std::net::tcp::impl-TcpListener::accept"
DRIVE = "http11::impl-Server::drive"
SESSION = "http11::impl-ServerProtocol::session"
FIRST = "http11::phase::impl-Phase-a-T::first_byte"
LINE = "http11::message::line"
PROBE = "handler_checks::outcomes::impl-Probe::"


def one(items, label):
    values = list(items)
    require(len(values) == 1, f"Expected one {label}, found {len(values)}")
    return values[0]


def listing(binary, table):
    # Several monomorphizations have identical symbol names. Keep addresses
    # until we have identified the reader reached from both adapter modes.
    result = {}
    for pc, (size, name) in table.items():
        if name not in (WORKER, DRIVE, SESSION, FIRST, LINE):
            continue
        text = subprocess.check_output([
            "objdump", "-d", "-Mintel", "--no-show-raw-insn", "--start-address=" + hex(pc),
            "--stop-address=" + hex(pc + size), binary], text=True)
        result[pc] = [(int(addr, 16), " ".join(op.split("#")[0].split("<")[0].split()))
                      for addr, op in re.findall(r"^\s*([0-9a-f]+):\s+(.+)$", text, re.M)]
        require(result[pc] and result[pc][0][0] == pc, f"Missing {name}")
    return result


def caller(table, bodies, name, callee):
    return one(((pc, i) for pc, code in bodies.items() if table[pc][1] == name
                for i, (_, op) in enumerate(code) if op == f"call {callee:x}"), name)


def sites(table, body, name):
    return [(i, int(op[5:], 16)) for i, (_, op) in enumerate(body)
            if re.fullmatch("call [a-f0-9]+", op) and table[int(op[5:], 16)][1] == name]


def site(table, body, name):
    return one(sites(table, body, name), name)


def instructions(body):
    return [op for _, op in body]


def same_phase(session, first, line):
    ops = instructions(session)
    require(ops[first-2] == ops[line-3] and re.fullmatch(r"lea rdi,\[rsp\+0x[0-9a-f]+\]", ops[first-2]),
            "Different head phase argument")
    if line == first + 4:
        raise ValueError("Ignored first_byte result")
    # The observed io::Result<bool> ABI uses 0xff in the low byte for
    # success. The next byte selects data (parse) versus EOF (return).
    def target(i):
        return f"{session[i][0]:x}"

    require(line == first + 16 and ops[first-4:first] == [
        "cmp QWORD PTR [rsp+0x30],0x0", "je " + target(first+5),
        "lea rdi,[rsp+0x1b8]", "mov rsi,QWORD PTR [rsp+0x30]"]
        and ops[first+1:line-3] == [
            "mov r10,rax", "mov QWORD PTR [rsp+0x80],r10", "mov QWORD PTR [rsp+0x78],rdx",
            "jmp " + target(first+6), "mov QWORD PTR [rsp+0x80],0x1ff",
            "movzx r8d,BYTE PTR [rsp+0x80]", "cmp r8d,0xff", "jne " + target(line+30),
            "mov r8,QWORD PTR [rsp+0x80]", "shr r8,0x8", "test r8b,r8b", "je " + target(line+4)]
        and ops[line-1] == "mov edx,0x2002" and ops[line+30] == "mov ebx,0x2"
        and ops[line+4:line+7] == ["movzx r8d,BYTE PTR [rsp+0x80]", "cmp r8d,0xff",
                                   "je " + target(line+21)] and ops[line+29] == "ret",
        "Unexpected session guard")


def repeated_line(session, first, second):
    # RFC 9112 §2.2. One empty request line permits one more read.
    # The same reader, output buffer and byte limit must be used. Check
    # the length branch too, so this cannot become an unconditional read.
    ops = instructions(session)
    require(second == first + 52 and ops[second-3:second+1] == ops[first-3:first+1]
            and ops[second-6:second-3] == [
                "mov r8,QWORD PTR [rsp+0x1b0]", "test r8,r8",
                f"jne {session[second+3][0]:x}"], "Unexpected repeat after empty line")


def socket_target(table, bodies, first, line):
    a, reader = site(table, bodies[first], refill.PHASE)
    b, parser = site(table, bodies[line], refill.PHASE)
    require(reader == parser, "Redirected head refill")
    start, scan = instructions(bodies[first]), instructions(bodies[line])
    require(start[6] == "mov rbp,rdi" and start[a-1] == "mov rdi,rbp"
            and scan[7] == "mov QWORD PTR [rsp],rdi" and scan[b-1] == "mov rdi,QWORD PTR [rsp]",
            "Unexpected phase reload")
    # Only a nonempty successful refill sets the high byte. Match the
    # error and success edges separately, including the common return.
    def target(i):
        return f"{bodies[first][a+i][0]:x}"

    require(start[a+1:a+15] == [
        "mov rsi,rcx", "mov rcx,rdx", "mov rdx,rax", "mov QWORD PTR [rsp],rdx",
        "mov QWORD PTR [rsp+0x8],rcx", "mov QWORD PTR [rsp+0x10],rsi",
        "test edx,edx", "jne " + target(15), "test rsi,rsi", "mov edx,0x0",
        "setne dl", "shl rdx,0x8", "or rdx,0xff", "jmp " + target(50)]
        and start[a+21:a+23] == ["cmp r10d,esi", "jne " + target(48)]
        and start[a+48:a+50] == ["mov rdx,QWORD PTR [rsp+0x8]", "mov rcx,QWORD PTR [rsp+0x10]"]
        and start[a+67:a+69] == ["mov rax,rdx", "mov rdx,rcx"], "Unexpected first_byte result")
    return reader


def reject(test, message, *args):
    try:
        test(*args)
    except ValueError as error:
        if str(error) != message:
            raise
    else:
        raise ValueError(f"Control escaped: {message}")


def head_reader(table, bodies, mode, callback):
    # Start with the actual application callback, then walk direct calls
    # backwards. These checks establish edges, not a proof of FD identity.
    probe = one((pc for pc, (_, name) in table.items() if name == PROBE + callback), callback)
    session, dispatch = caller(table, bodies, SESSION, probe)
    drive, enter = caller(table, bodies, DRIVE, session)
    worker, drive_call = caller(table, bodies, WORKER, drive)
    accept, _ = site(table, bodies[worker], ACCEPT)
    require(accept < drive_call and bodies[worker][drive_call-1][1] == "lea r9,[rsp+0x88]",
            "Missing listener slot")
    require(instructions(bodies[drive])[enter-8:enter-3] == [
        "mov QWORD PTR [rsp+0x48],0x0", "mov QWORD PTR [rsp+0x50],0x0",
        "lea rdi,[rbp+0x8]", "lea rsi,[rsp+0x28]", "mov rdx,QWORD PTR [rsp+0x10]"],
        "Missing empty connection reader")
    body = bodies[session]
    first_call, first = site(table, body, FIRST)
    calls = sites(table, body, LINE)
    require(bool(calls), "Missing request line")
    line_call, line = calls[0]
    require(first_call < line_call < dispatch, "Unrecognized request-head order")
    same_phase(body, first_call, line_call)
    require(len(calls) == 2 and calls[1][0] < dispatch, "Expected two request-line reads")
    second = calls[1][0]
    repeated_line(body, line_call, second)
    wrong = body.copy()
    wrong[second-3] = (wrong[second-3][0], "lea rdi,[rsp+0x8]")
    reject(repeated_line, "Unexpected repeat after empty line", wrong, line_call, second)
    reader = socket_target(table, bodies, first, line)

    wrong = body.copy()
    wrong[line_call-3] = (wrong[line_call-3][0], "lea rdi,[rsp+0x8]")
    reject(same_phase, "Different head phase argument", wrong, first_call, line_call)
    wrong = body.copy()
    guard = first_call + 8
    wrong[guard] = (wrong[guard][0], wrong[guard][1].replace("jne ", "je "))
    reject(same_phase, "Unexpected session guard", wrong, first_call, line_call)
    # Redirect to a real, same-named specialization. A name-only check would pass.
    redirected = bodies[line].copy()
    i, _ = site(table, redirected, refill.PHASE)
    other = next(pc for pc, (_, name) in table.items() if name == refill.PHASE and pc != reader)
    redirected[i] = (redirected[i][0], f"call {other:x}")
    reject(socket_target, "Redirected head refill", table, {first: bodies[first], line: redirected}, first, line)
    print(f"{mode}: worker {worker:x}, drive {drive:x}, session {session:x}, "
          f"first_byte {first:x}, line {line:x}, reader {reader:x}", flush=True)
    return reader


def traces(binary):
    table = refill.symbols(binary)
    bodies = listing(binary, table)
    readers = [head_reader(table, bodies, mode, callback)
               for mode, callback in (("buffered", "handle"), ("streaming", "pull"))]
    require(readers[0] == readers[1], "Different listener readers")
    budget = one((pc for pc, (_, name) in table.items() if name == refill.BUDGET), "clock")
    refill.clock(refill.decode(binary, table, budget))
    code = refill.decode(binary, table, readers[0])
    pre, post = [i for i, ins in enumerate(code) if ins == ("call", refill.BUDGET)]
    read = one((i for i, ins in enumerate(code) if ins == ("call", "_read")), "socket read")
    require(pre < read < post and code[post+1:post+3] == [("mov", "rcx,rax"), ("test", "rcx,rcx")]
            and code[post+3][0] == "jne", "Unexpected post-read guard")
    healthy = list(refill.paths(code))
    print(f"Shared reader: {len(healthy)} symbolic paths, {len(set(healthy))} distinct traces", flush=True)
    reversed_test = code.copy()
    reversed_test[post+3] = ("je", code[post+3][1])
    return healthy, list(refill.paths(reversed_test))


def replay(work, healthy, altered):
    check = run_path(str(ROOT / "evidence/check-refill.py"))["check_module"]
    source = ROOT / "src/rattle/clock/src/lib.rt"
    (work / "ClockSpec.lean").write_text(translate(source.read_text()))
    check(work, "ClockSpec")
    for module in ("PhaseClock", "ClockBridge", "Refill"):
        shutil.copyfile(ROOT / "lean" / (module + ".lean"), work / (module + ".lean"))
        check(work, module)
    lines = ["import Refill", "open Refill"]
    for name, events in (("buffered", healthy), ("streaming", healthy), ("reversedGuard", altered)):
        rows = ["[" + ", ".join(row) + "]" for row in events]
        lines.append(f"def {name} : List Trace := [\n  " + ",\n  ".join(rows) + "]")
        if name != "reversedGuard":
            lines.append(f"theorem {name}Valid : checked {name} = true := by decide\n"
                         f"def {name}Publication := @publish_iff {name} {name}Valid\n"
                         f"#print axioms {name}Publication")
    lines.append("""
theorem rejected : checked reversedGuard = false := by decide
theorem latePublication :
    reversedGuard.any (fun p => enabled 1 0 p && p.getLast? == some .publish) = true := by decide
#print axioms rejected
#print axioms latePublication""")
    (work / "NativeReader.lean").write_text("\n".join(lines) + "\n")
    check(work, "NativeReader")


def published(path):
    binary = path.resolve(strict=True)
    data = binary.read_bytes()
    require(data == binary.with_suffix(".verdict").read_bytes(), "Adapter differs from verdict")
    print(binary, sha256(data).hexdigest(), flush=True)
    return binary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, default=ROOT / "src/rattle/bazel-bin/handler_checks")
    parser.add_argument("--previous", type=Path, help="also require rejection of a pre-#100 adapter")
    args = parser.parse_args()
    results = traces(published(args.binary))
    if args.previous:
        reject(traces, "Ignored first_byte result", published(args.previous))
        print("Detected the previous caller ignoring the first read result", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        replay(Path(tmp), *results)
