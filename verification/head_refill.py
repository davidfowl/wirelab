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


def polled_drive(body, enter):
    # The listener now passes a slot and a readiness callback as a tuple.
    # Check the branch and argument layout, not the indirect callee's identity.
    ops = instructions(body)
    require(ops[6] == "mov QWORD PTR [rsp+0x10],r9" and ops[enter-19:enter-15] == [
        "mov QWORD PTR [rsp+0x48],0x0", "mov QWORD PTR [rsp+0x50],0x0",
        "cmp QWORD PTR [rsp+0x10],0x0", f"je {body[enter-10][0]:x}"]
        and re.fullmatch(r"lea r9,\[rip\+0x[0-9a-f]+\]", ops[enter-15])
        and re.fullmatch(r"lea rcx,\[rip\+0x[0-9a-f]+\]", ops[enter-14])
        and ops[enter-13:enter] == [
            "mov rcx,QWORD PTR [rcx]", "mov rdx,QWORD PTR [rsp+0x10]",
            f"jmp {body[enter-9][0]:x}", "xor edx,edx", "lea rdi,[rbp+0x40]",
            "mov QWORD PTR [rsp+0x58],rdx", "mov QWORD PTR [rsp+0x60],r9",
            "mov QWORD PTR [rsp+0x68],rcx", "lea rsi,[rsp+0x28]",
            "mov rdx,QWORD PTR [rsp+0x18]", "lea rcx,[rsp+0x20]",
            "mov r8,QWORD PTR [rsp+0x8]", "lea r9,[rsp+0x58]"],
        "Missing empty connection reader")


def polled_session(session, first, line):
    # The no-slot and EOF blocks are now out of line. Follow their direct
    # branch targets so unrelated code motion cannot change the check.
    ops = instructions(session)

    def target(i):
        return f"{session[i][0]:x}"

    def destination(i, jump):
        return one((j for j, (pc, _) in enumerate(session) if ops[i] == f"{jump} {pc:x}"),
                   "direct session branch")

    absent = destination(first-9, "je")
    eof = destination(line+4, "jmp")
    require(line == first + 14 and ops[12:18] == [
        "mov rax,QWORD PTR [r9]", "mov QWORD PTR [rsp+0x38],rax",
        "mov rax,QWORD PTR [r9+0x8]", "mov QWORD PTR [rsp+0x40],rax",
        "mov rax,QWORD PTR [r9+0x10]", "mov QWORD PTR [rsp+0x48],rax"]
        and ops[first-10] == "cmp QWORD PTR [rsp+0x38],0x0"
        and ops[first-8:first] == [
            "mov r11,QWORD PTR [rsp+0x38]", "mov QWORD PTR [rsp+0x4b8],r11",
            "mov r11,QWORD PTR [rsp+0x40]", "mov QWORD PTR [rsp+0x4c0],r11",
            "mov r11,QWORD PTR [rsp+0x48]", "mov QWORD PTR [rsp+0x4c8],r11",
            "lea rdi,[rsp+0x1e8]", "lea rsi,[rsp+0x4b8]"]
        and ops[absent:absent+2] == ["mov QWORD PTR [rsp+0x98],0x1ff", "jmp " + target(first+7)]
        and ops[first+1:line-3] == [
            "mov r10,rax", "mov QWORD PTR [rsp+0x98],r10", "mov QWORD PTR [rsp+0x90],rdx",
            "movzx r8d,BYTE PTR [rsp+0x98]", "cmp r8d,0xff", "jne " + target(line+5),
            "mov r8,QWORD PTR [rsp+0x98]", "shr r8,0x8", "test r8b,r8b", "je " + target(line+3)]
        and ops[line-2:line] == ["lea rsi,[rsp+0x1d0]", "mov edx,0x2002"]
        and ops[line+1:line+4] == ["mov r10,rax", "jmp " + target(line+6),
                                  "mov QWORD PTR [rsp+0xa0],0x1"]
        and ops[line+5] == "mov r10d,0x2"
        and ops[eof:eof+3] == ["movzx r8d,BYTE PTR [rsp+0x98]", "cmp r8d,0xff", "je " + target(eof+17)]
        and ops[eof+17] == "lea rdi,[rsp+0x1d0]" and ops[eof+19:eof+26] == [
            "mov rax,QWORD PTR [rsp+0xa0]", "add rsp,0x808", "pop r13", "pop r12", "pop rbp", "pop rbx", "ret"],
        "Unexpected session guard")


def same_phase(session, first, line, polled):
    ops = instructions(session)
    require(ops[first-2] == ops[line-3] and re.fullmatch(r"lea rdi,\[rsp\+0x[0-9a-f]+\]", ops[first-2]),
            "Different head phase argument")
    if line == first + 4:
        raise ValueError("Ignored first_byte result")
    if polled:
        return polled_session(session, first, line)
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


def repeated_line(session, first, second, polled):
    # RFC 9112 §2.2. One empty request line permits one more read.
    # The same reader, output buffer and byte limit must be used. Check
    # the length branch too, so this cannot become an unconditional read.
    ops = instructions(session)
    length = "0x1e0" if polled else "0x1b0"
    require(second == first + (27 if polled else 52) and ops[second-3:second+1] == ops[first-3:first+1]
            and ops[second-6:second-3] == [
                f"mov r8,QWORD PTR [rsp+{length}]", "test r8,r8",
                f"jne {session[second+3][0]:x}"], "Unexpected repeat after empty line")


def prompt_read(body, a):
    """Follow the direct branches on either side of the common refill at a."""
    ops = instructions(body)

    def match(i, *expected):
        def address(m):
            return f"{body[a+int(m[1])][0]:x}"
        return ops[a+i:a+i+len(expected)] == [re.sub(r"@(-?\d+)", address, op) for op in expected]

    load = "movzx edx,BYTE PTR [rbp+0x2a]"
    clear = "mov BYTE PTR [rbp+0x2a],0x0"
    # Compare the original nanosecond limit. Both the prompt path and
    # readiness success go to the same Phase refill with rbp as receiver.
    require(match(-92, "mov rdx,QWORD PTR [rbp+0x20]", "cmp rdx,0x5f5e100", "mov edx,0x0",
                  "seta dl", "mov BYTE PTR [rbp+0x2a],dl", load, "test edx,edx", "jne @-1",
                  "lea rdi,[rbp+0x10]")
            and match(-82, "mov r10,rax", "test r10,r10", "je @100")
            and match(-50, "call QWORD PTR [r10-0x8]", "mov r10,rax", "mov rsi,rdx",
                      "mov QWORD PTR [rsp+0x30],r10", "mov QWORD PTR [rsp+0x38],rsi",
                      "movzx esi,r10b", "cmp esi,0xff", "jne @-35", "shr r10,0x8",
                      "test r10b,r10b", "jne @-1", load, "test edx,edx", "je @-84", "jmp @-1")
            and match(-29, "cmp r10d,esi", "jne @104")
            and match(100, "mov BYTE PTR [rbp+0x29],0x1", "mov BYTE PTR [rbp+0x0],0x1",
                      "mov edx,0x1501", "jmp @67")
            and match(111, "mov BYTE PTR [rbp+0x2b],r10b", "mov rdx,QWORD PTR [rsp+0x40]",
                      "mov rcx,QWORD PTR [rsp+0x48]", "jmp @67"), "Unexpected readiness guard")
    # Check retry edges and the clearing of the probe, timeout and error
    # fields. The actual errno mapping is tested on the TCP adapter.
    require(match(1, "mov r10,rax", "mov rsi,rdx", "mov rdi,rcx", "test r10d,r10d", "jne @13",
                  "test rdi,rdi", "mov r8d,0x0", "setne r8b", "mov rdx,r8", "shl rdx,0x8",
                  "or rdx,0xff", "jmp @67", "mov QWORD PTR [rsp+0x20],rsi",
                  "mov QWORD PTR [rsp+0x28],rdi", "movzx esi,BYTE PTR [rbp+0x2a]", "test esi,esi",
                  "je @29", "movzx esi,BYTE PTR [rbp+0x0]", "test esi,esi", "je @29")
            and match(27, "cmp r10d,esi", "je @37")
            and match(35, "cmp r10d,esi", "jne @115", clear,
                      "mov BYTE PTR [rbp+0x0],0x0", "mov BYTE PTR [rbp+0x2b],0xff")
            and all(match(i, "je @-87") for i in (42, 44, 46))
            and match(63, load, "test edx,edx", "je @-84", "jmp @-1", clear)
            and match(87, "mov rax,rdx", "mov rdx,rcx")
            and match(115, "mov rdx,QWORD PTR [rsp+0x20]", "mov rcx,QWORD PTR [rsp+0x28]",
                      "jmp @67"), "Unexpected first_byte result")


def polled_read(body, a):
    ops = instructions(body)

    def target(i):
        return f"{body[a+i][0]:x}"

    # A positive readiness result permits the refill. A short wait retries
    # the original budget. Timeout returns an error through slot resume.
    require(ops[a-90] == "lea rdi,[rbp+0x10]"
            and ops[a-88:a-85] == ["mov r10,rax", "test r10,r10", "je " + target(83)]
            and ops[a-56:a-44] == [
                "call QWORD PTR [r10-0x8]", "mov r10,rax", "mov rsi,rdx",
                "mov QWORD PTR [rsp+0x20],r10", "mov QWORD PTR [rsp+0x28],rsi",
                "movzx esi,r10b", "cmp esi,0xff", "jne " + target(-44),
                "shr r10,0x8", "test r10b,r10b", "jne " + target(-1), "jmp " + target(-90)]
            and ops[a-38:a-36] == ["cmp r10d,esi", "jne " + target(-12)]
            and ops[a-4:a-1] == ["mov rdx,QWORD PTR [rsp+0x30]", "mov rcx,QWORD PTR [rsp+0x38]",
                                 "jmp " + target(51)]
            and ops[a+83:a+87] == ["mov BYTE PTR [rbp+0x29],0x1", "mov BYTE PTR [rbp+0x0],0x1",
                                   "mov edx,0x1501", "jmp " + target(51)], "Unexpected readiness guard")
    require(ops[a+1:a+16] == [
        "mov r10,rax", "mov rsi,rdx", "mov rdi,rcx", "mov QWORD PTR [rsp+0x20],r10",
        "mov QWORD PTR [rsp+0x28],rsi", "mov QWORD PTR [rsp+0x30],rdi",
        "test r10d,r10d", "jne " + target(16), "test rdi,rdi", "mov edi,0x0", "setne dil",
        "mov rdx,rdi", "shl rdx,0x8", "or rdx,0xff", "jmp " + target(51)]
        and ops[a+22:a+24] == ["cmp r10d,esi", "jne " + target(49)]
        and ops[a+49:a+51] == ["mov rdx,QWORD PTR [rsp+0x28]", "mov rcx,QWORD PTR [rsp+0x30]"]
        and ops[a+70:a+72] == ["mov rax,rdx", "mov rdx,rcx"], "Unexpected first_byte result")


def socket_target(table, bodies, first, line, polled):
    a, reader = site(table, bodies[first], refill.PHASE)
    b, parser = site(table, bodies[line], refill.PHASE)
    require(reader == parser, "Redirected head refill")
    start, scan = instructions(bodies[first]), instructions(bodies[line])
    require(start[7 if polled else 6] == "mov rbp,rdi" and start[a-1] == "mov rdi,rbp"
            and scan[7] == "mov QWORD PTR [rsp],rdi" and scan[b-1] == "mov rdi,QWORD PTR [rsp]",
            "Unexpected phase reload")
    if polled:
        budget, _ = site(table, bodies[first], refill.BUDGET)
        if budget == a-83:
            prompt_read(bodies[first], a)
            for offset, message in ((-85, "Unexpected readiness guard"), (-40, "Unexpected readiness guard"),
                                    (36, "Unexpected first_byte result")):
                wrong = bodies[first].copy()
                pc, op = wrong[a+offset]
                wrong[a+offset] = pc, op.replace("jne ", "je ")
                reject(prompt_read, message, wrong, a)
            return reader
        require(budget == a-89, "Missing readiness budget")
        polled_read(bodies[first], a)
        wrong = bodies[first].copy()
        pc, op = wrong[a-46]
        wrong[a-46] = pc, op.replace("jne ", "je ")
        reject(polled_read, "Unexpected readiness guard", wrong, a)
        return reader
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
    slot = bodies[worker][drive_call-1][1]
    polled = slot == "lea r9,[rsp+0xd8]"
    require(accept < drive_call and (polled or slot == "lea r9,[rsp+0x88]"), "Missing listener slot")
    if polled:
        polled_drive(bodies[drive], enter)
    else:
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
    same_phase(body, first_call, line_call, polled)
    require(len(calls) == 2 and calls[1][0] < dispatch, "Expected two request-line reads")
    second = calls[1][0]
    repeated_line(body, line_call, second, polled)
    wrong = body.copy()
    wrong[second-3] = (wrong[second-3][0], "lea rdi,[rsp+0x8]")
    reject(repeated_line, "Unexpected repeat after empty line", wrong, line_call, second, polled)
    reader = socket_target(table, bodies, first, line, polled)

    wrong = body.copy()
    wrong[line_call-3] = (wrong[line_call-3][0], "lea rdi,[rsp+0x8]")
    reject(same_phase, "Different head phase argument", wrong, first_call, line_call, polled)
    wrong = body.copy()
    guard = first_call + (6 if polled else 8)
    wrong[guard] = (wrong[guard][0], wrong[guard][1].replace("jne ", "je "))
    reject(same_phase, "Unexpected session guard", wrong, first_call, line_call, polled)
    # Redirect to a real, same-named specialization. A name-only check would pass.
    redirected = bodies[line].copy()
    i, _ = site(table, redirected, refill.PHASE)
    other = next(pc for pc, (_, name) in table.items() if name == refill.PHASE and pc != reader)
    redirected[i] = (redirected[i][0], f"call {other:x}")
    reject(socket_target, "Redirected head refill", table, {first: bodies[first], line: redirected}, first, line, polled)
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
