"""Extract deadline observations from the two x86-64 Phase::fill_buf bodies.

This is a deliberately restricted decoder for the native Rattle hello build.
Calls have specified ABI summaries. Only successful refills are in scope.
Both arms of an unknown comparison are explored. Unsupported instructions,
addresses, callees or result discriminants stop extraction.
"""
from dataclasses import dataclass, field
import re
import subprocess

STEP = "http11::request_body::impl-RequestBody-a-T::step"
PHASE = "http11::phase::impl-BufRead-for-Phase-T::fill_buf"
BUDGET = "http11::phase::impl-Budget::remaining"
BUFFER = "std::io::buf_reader::impl-BufRead-for-BufReader-R::fill_buf"
ELAPSED = "std::time::instant::impl-Instant::elapsed"
MINIMUM = "core::lang::rust::integers::impl-u64::min"
PROMPT_NS = 100_000_000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def symbols(binary):
    result = {}
    listing = subprocess.check_output(["nm", "-S", "--defined-only", binary], text=True)
    for line in listing.splitlines():
        fields = line.split(maxsplit=3)
        if len(fields) == 4 and fields[2] in ("t", "T"):
            address, size, _, name = fields
            result[int(address, 16)] = (int(size, 16), name)
    return result


def decode(binary, table, start):
    size, name = table[start]
    listing = subprocess.check_output([
        "objdump", "-d", "-Mintel", "--no-show-raw-insn", "--start-address=" + hex(start),
        "--stop-address=" + hex(start + size), binary], text=True)
    code = {}
    for line in listing.splitlines():
        match = re.fullmatch(r"\s*([0-9a-f]+):\s+(.+)", line)
        if not match:
            continue
        pc = int(match[1], 16)
        ins = " ".join(match[2].split("#")[0].split()).removeprefix("rex ")
        op, _, args = ins.partition(" ")
        if op == "call" or op.startswith("j"):
            target = args.split()[0]
            if target != "rax":
                dest = int(target, 16)
                if start <= dest < start + size:
                    args = dest
                else:
                    require(dest in table, f"Unresolved target {target}")
                    args = table[dest][1]
        code[pc] = op, args
    require(code and min(code) == start, f"Missing body for {name}")
    index = {pc: i for i, pc in enumerate(code)}
    return [(op, index[arg] if isinstance(arg, int) else arg) for op, arg in code.values()]


def clock(code):
    # The native compiler inlines the translated clock in Budget::remaining.
    # Match every operand and branch destination, including the saved budget
    # pointer used for both the Instant and the limit at offset 16.
    expected = [
        ("sub", "rsp,0x18"), ("cmp", "rsp,r15"), ("jl", "_overflow"),
        ("mov", "QWORD PTR [rsp],rdi"), ("mov", "rdi,QWORD PTR [rsp]"), ("call", ELAPSED),
        ("mov", "r10,rax"), ("mov", "rcx,rdx"), ("mov", "eax,0x3b9aca00"),
        ("mul", "r10"), ("mov", "r10,rax"), ("mov", "ecx,ecx"),
        ("add", "rcx,r10"), ("cmp", "rcx,r10"), ("adc", "rdx,0x0"),
        ("mov", "rsi,rcx"), ("xor", "rsi,rcx"), ("or", "rsi,rdx"),
        ("test", "rsi,rsi"), ("je", 21), ("mov", "rcx,0xffffffffffffffff"),
        ("mov", "rax,QWORD PTR [rsp]"), ("mov", "rdx,QWORD PTR [rax+0x10]"),
        ("cmp", "rcx,rdx"), ("jb", 28), ("xor", "eax,eax"),
        ("add", "rsp,0x18"), ("ret", ""), ("sub", "rdx,rcx"),
        ("mov", "rax,rdx"), ("add", "rsp,0x18"), ("ret", ""),
    ]
    require(code == expected, "Unrecognized elapsed time conversion or deadline arithmetic")


@dataclass(frozen=True)
class Address:
    base: str
    offset: int = 0


@dataclass(frozen=True)
class Sample:
    number: int
    # None denotes the full result. True denotes a Boolean equality-to-zero.
    when_zero: bool | None = None


@dataclass
class State:
    regs: dict = field(default_factory=lambda: {"rdi": Address("phase"), "rsp": Address("stack")})
    memory: dict = field(default_factory=dict)
    flags: object = None
    trace: tuple = ()
    samples: int = 0
    read: bool = False
    error_offset: int = 42

    def fork(self):
        return State(self.regs.copy(), self.memory.copy(), self.flags,
                     self.trace, self.samples, self.read, self.error_offset)


def address(state, expr):
    if expr in ("[r8+rcx*1]", "[r9+rdx*1]") or expr.startswith("[rip+"):
        return None  # payload address or static storage, never the budget
    m = re.fullmatch(r"\[(\w+)([+-]0x[0-9a-f]+)?\]", expr)
    require(m, f"Unsupported address {expr}")
    base = state.regs.get(m[1])
    if isinstance(base, Address):
        return Address(base.base, base.offset + int(m[2] or "0", 0))
    return None


def location(state, operand):
    if "[" in operand:
        width, _, expr = operand.split()
        return address(state, expr), {"QWORD": 8, "DWORD": 4, "BYTE": 1}[width]
    if operand in ("al", "cl"):
        return "r" + operand[0] + "x", 1
    if re.fullmatch(r"r[0-9]+[db]", operand):
        return operand[:-1], 4 if operand[-1] == "d" else 1
    if operand.startswith("e"):
        return "r" + operand[1:], 4
    return operand, 8


def value(state, operand):
    if operand.startswith("0x"):
        return int(operand, 16)
    key, width = location(state, operand)
    if isinstance(key, Address):
        if key == Address("phase", 8) and width == 8:
            return Address("reader")
        v = state.memory.get((key, width))
    else:
        v = state.regs.get(key)
    if width == 8:
        return v
    if isinstance(v, int):
        return v % (1 << (8 * width))
    if isinstance(v, Sample) and v.when_zero is not None:
        return v
    return None


def store(state, operand, v):
    key, width = location(state, operand)
    require(key is not None, f"Unresolved write {operand}")
    if isinstance(key, Address):
        if key.base == "phase":
            # timed_out, saw_byte, expired and read_error. The reader at 8
            # and budget at [16, 40) must stay intact (#13).
            require(width == 1 and key.offset in (0, 40, 41, state.error_offset), "Write aliases phase budget")
        elif key.base == "reader":
            require(width == 8 and key.offset in (32, 40), "Unexpected buffer write")
        else:
            require(key.base == "stack", f"Unsupported store {key}")
        for old, n in list(state.memory):
            if old.base == key.base and old.offset < key.offset + width and key.offset < old.offset + n:
                del state.memory[old, n]
        state.memory[key, width] = v
    else:
        if width == 1:
            # Only sete writes al. The next instruction must zero-extend it.
            require(isinstance(v, Sample) and v.when_zero is not None, "Unexpected byte register")
        state.regs[key] = v


# These helpers cannot modify the phase budget or the caller's spills under
# the ABI assumptions in evidence/REFILL.md. The one indirect call installs
# the transport timeout in the generic implementation.
HELPERS = {
    "_table_0", "core::convert::impl-Into-U-for-T::into",
    "std::io::buf_reader::impl-BufReader-R-2::buffer",
    "core::slice::ends::impl-RefSlice-a-T::is_empty",
    "std::io::buf_reader::impl-BufReader-R-2::get_ref",
    "core::time::impl-Duration::from_nanos", "std::io::error::impl-Error::kind",
    "core::result::Result::impl-Drop::drop", "http11::phase::impl-TimedRead-for-TcpStream::read_timeout",
    "alloc::vec::impl-Drop-for-Vec-T-A::drop", "heap::alloc::impl-Allocator-for-Heap::deallocate",
}


def call(state, target):
    argument = state.regs.get("rdi")
    if target == MINIMUM:
        # #131. Generic timeout selection. Its result is deliberately
        # unknown and cannot substitute for the post-read observation.
        require(not state.read and state.error_offset == 43 and argument == Sample(1)
                and state.regs.get("rsi") == PROMPT_NS, "Unexpected probe minimum")
    for r in ("rax", "rdi", "rsi", "rdx", "rcx", "r8", "r9", "r10", "r11"):
        state.regs.pop(r, None)
    state.flags = None
    if target == BUDGET:
        require(argument == Address("phase", 16), "Sample uses a different budget")
        state.samples += 1
        state.regs["rax"] = Sample(state.samples)
        state.trace += (f".observe {state.samples}",)
    elif target in (BUFFER, "_read"):
        require(not state.read, "Multiple refills on one path")
        state.read = True
        state.trace += (".refill",)
        if target == BUFFER:
            require(argument == Address("reader"), "Different buffer")
            state.regs["rax"] = 0  # Result::Ok
        else:
            state.regs["rax"] = "nonnegative"  # successful socket read
    elif target == "rax":
        require(not state.read, "Indirect call after refill")
    elif target != MINIMUM:
        require(target in HELPERS, f"Unexpected callee {target}")


def compare(op, left, right):
    if op == "test":
        require(left == right, "Unexpected test operands")
        if left == "nonnegative":
            return "nonnegative"
        right = 0
    if isinstance(left, Sample) and right == 0:
        return Sample(left.number, not left.when_zero)
    if isinstance(left, int) and isinstance(right, int):
        return left == right
    return None


def step(state, op, args):
    if op == "call":
        call(state, args)
        return
    if op in ("push", "pop"):
        require(args == "rbp", f"Unexpected {op}")
        sp = state.regs["rsp"]
        state.regs["rsp"] = Address("stack", sp.offset + (-8 if op == "push" else 8))
        if op == "pop":
            state.regs.pop("rbp", None)
        return
    if op == "sete":
        require(isinstance(state.flags, Sample), "Unrecognized comparison result")
        store(state, args, state.flags)
        return
    dst, *src = args.split(",")
    if op in ("mov", "movzx", "movabs"):
        store(state, dst, value(state, src[0]))
    elif op == "lea":
        store(state, dst, address(state, src[0]))
    elif op in ("test", "cmp"):
        state.flags = compare(op, value(state, dst), value(state, src[0]))
    elif op == "mul":
        store(state, "rax", None)
        store(state, "rdx", None)
        state.flags = None
    elif op == "or":
        # Generic saw_byte update. The payload length is unknown, so the
        # combined flag is also unknown and cannot stand for a clock sample.
        require(re.fullmatch(r"rax,QWORD PTR \[rbp-0x[0-9a-f]+\]", args)
                and state.regs.get("rbp") == Address("stack", -8), "Unexpected flag operand")
        store(state, dst, None)
        state.flags = None
    elif op in ("sub", "add", "imul", "shr", "shl", "xor", "cmovae"):
        v = None
        if dst == "rsp" and op in ("sub", "add"):
            offset = state.regs["rsp"].offset + (-1 if op == "sub" else 1) * int(src[0], 16)
            v = Address("stack", offset)
        elif op == "xor" and dst == src[0]:
            v = 0
        store(state, dst, v)
        state.flags = None
    else:
        raise ValueError(f"Unexpected instruction {op} {args}")


# Exact saw_byte |= len != 0 sequences in the socket specializations.
# The stale build leaves the first clock observation live in rcx.
SAW_BYTE = {
    (("setne", "cl"), ("movzx", "edx,BYTE PTR [rbp+0x28]"),
     ("or", "ecx,edx"), ("mov", "BYTE PTR [rbp+0x28],cl")): "rcx",
    (("setne", "r8b"), ("movzx", "edx,BYTE PTR [rbp+0x28]"),
     ("or", "edx,r8d"), ("mov", "BYTE PTR [rbp+0x28],dl")): "r8",
}

# The stale #131 build keeps the first sample in r10. This sequence
# computes the payload address from the reader's allocation and cursor.
PAYLOAD = [
    ("mov", "rdx,QWORD PTR [rcx+0x8]"), ("mov", "r9,QWORD PTR [rcx+0x28]"),
    ("mov", "rcx,QWORD PTR [rcx+0x20]"), ("lea", "rsi,[rdx+rcx*1]"),
]


def paths(code):
    # #131 inserts a read-only probe flag at the old read_error offset.
    # Keep the old layout for saved verdicts and forbid writes to the flag.
    probe = (("movzx", "eax,BYTE PTR [rsi+0x2a]") in code or
             ("movzx", "ecx,BYTE PTR [rbp+0x2a]") in code)
    pending = [(0, State(error_offset=43 if probe else 42))]
    while pending:
        pc, state = pending.pop()
        while True:
            op, arg = code[pc]
            if op == "ret":
                if state.read:
                    tag = state.regs.get("rax")
                    require(tag in (0, 1), f"Unknown return discriminant {tag}")
                    timed_out = state.memory.get((Address("phase"), 1)) == 1
                    result = ".publish" if tag == 0 else ".timeout" if timed_out else ".error"
                    yield state.trace + (result,)
                break
            if (op, arg) == ("call", "_panic"):
                break
            if (op, arg) == ("jl", "_overflow"):
                pc += 1  # returning paths only
                continue
            if op.startswith("j"):
                require(isinstance(arg, int) and pc < arg < len(code), "Nonlocal or cyclic branch")
                if op == "jmp":
                    pc = arg
                    continue
                if op == "jge" and state.flags == "nonnegative":
                    pc = arg
                    continue
                require(op in ("je", "jne", "jbe"), f"Unexpected branch {op}")
                for taken in (False, True):
                    other = state.fork()
                    if op in ("je", "jne"):
                        eq = (op == "je") == taken
                        if isinstance(state.flags, bool) and state.flags != eq:
                            continue
                        if isinstance(state.flags, Sample):
                            live = eq != state.flags.when_zero
                            other.trace += (f".guard {state.flags.number} {str(live).lower()}",)
                    pending.append((arg if taken else pc + 1, other))
                break
            if op == "sete":
                require(code[pc + 1] == ("movzx", "eax,al"), "Partial register not extended")
            if code[pc:pc + 4] == PAYLOAD:
                require(state.regs.get("rcx") == Address("reader"), "Unexpected payload source")
                for load in PAYLOAD[:3]:
                    step(state, *load)
                store(state, "rsi", None)  # payload address, never a clock observation
                pc += 4
                continue
            if op == "cmovbe":
                # Inlined unsigned min(remaining, 100 ms) in the TCP reader.
                require(probe and not state.read and state.regs.get("r10") == Sample(1)
                        and state.regs.get("rcx") == PROMPT_NS
                        and code[pc-2:pc+1] == [("cmp", "r10,0x5f5e100"), ("mov", "ecx,0x5f5e100"),
                                               ("cmovbe", "rcx,r10")], "Unexpected probe minimum")
                state.regs["rcx"] = None
                pc += 1
                continue
            if op == "setne":
                register = SAW_BYTE.get(tuple(code[pc:pc + 4]))
                require(register and state.regs.get("rbp") == Address("phase"), "Unexpected saw_byte update")
                state.regs[register] = state.regs["rdx"] = state.flags = None
                store(state, "BYTE PTR [rbp+0x28]", None)
                pc += 4
                continue
            step(state, op, arg)
            pc += 1


def check_call_sites(binary, table):
    # Establish a direct call site from RequestBody::step for each body.
    # This does not prove that a live request reaches a particular site.
    readers = {pc for pc, (_, name) in table.items() if name == PHASE}
    targets = []
    for pc, (size, name) in table.items():
        if name != STEP:
            continue
        listing = subprocess.check_output([
            "objdump", "-d", "-Mintel", "--no-show-raw-insn", "--start-address=" + hex(pc),
            "--stop-address=" + hex(pc + size), binary], text=True)
        calls = [int(a, 16) for a in re.findall(r"\bcall\s+([0-9a-f]+)\s+<", listing)]
        found = [a for a in calls if a in readers]
        require(len(found) == 1, "Expected one reader call per RequestBody::step")
        targets.extend(found)
    require(len(targets) == 2 and set(targets) == readers, "Expected both RequestBody call sites")


def extract(binary):
    table = symbols(binary)
    check_call_sites(binary, table)
    [budget] = [pc for pc, (_, name) in table.items() if name == BUDGET]
    clock(decode(binary, table, budget))
    result = {}
    for start, (_, name) in table.items():
        if name != PHASE:
            continue
        code = decode(binary, table, start)
        [reader] = [target for op, target in code if op == "call" and target in (BUFFER, "_read")]
        require(reader not in result, "Repeated reader")
        traces = list(paths(code))
        require(traces, "No modeled successful refills")
        result[reader] = traces
    require(result.keys() == {BUFFER, "_read"}, "Missing reader specialization")
    return result


def controls(binary):
    """Perturb decoded instructions, separately from the compiled mutation."""
    table = symbols(binary)
    routines = {name: [] for name in (PHASE, BUDGET)}
    for pc, (_, name) in table.items():
        if name in routines:
            routines[name].append(decode(binary, table, pc))
    [helper] = routines[BUDGET]
    [generic] = [c for c in routines[PHASE] if ("call", BUFFER) in c]
    [socket] = [c for c in routines[PHASE] if ("call", "_read") in c]

    def reject(check, message):
        try:
            check()
        except ValueError as e:
            if message not in str(e):
                raise
        else:
            raise ValueError(f"Failed control: {message}")

    wrong_limit = helper.copy()
    compare = wrong_limit.index(("jb", 28))
    wrong_limit[compare] = ("ja", 28)
    reject(lambda: clock(wrong_limit), "deadline arithmetic")

    # Deliberately pass a different address on the second call.
    wrong_budget = socket.copy()
    _, post = [i for i, ins in enumerate(socket) if ins == ("call", BUDGET)]
    require(socket[post - 1] == ("lea", "rdi,[rbp+0x10]"), "Unexpected budget argument")
    wrong_budget[post - 1] = ("lea", "rdi,[rbp+0x18]")
    reject(lambda: list(paths(wrong_budget)), "different budget")

    # Move the post-refill timeout byte into the last byte of the budget.
    # Extra observer flags must not widen the permitted stores into it.
    alias = socket.copy()
    flag = alias.index(("mov", "BYTE PTR [rbp+0x0],0x1"), post)
    alias[flag] = ("mov", "BYTE PTR [rbp+0x27],0x1")
    reject(lambda: list(paths(alias)), "Write aliases phase budget")

    if ("cmovbe", "rcx,r10") in socket:
        flag_alias = socket.copy()
        flag_alias[flag] = ("mov", "BYTE PTR [rbp+0x2a],0x1")
        reject(lambda: list(paths(flag_alias)), "Write aliases phase budget")
        wrong_cap = socket.copy()
        wrong_cap[wrong_cap.index(("cmovbe", "rcx,r10"))] = ("cmovbe", "rax,r10")
        reject(lambda: list(paths(wrong_cap)), "Unexpected probe minimum")
        wrong_arg = generic.copy()
        wrong_arg[wrong_arg.index(("call", MINIMUM)) - 1] = ("mov", "esi,0x1")
        reject(lambda: list(paths(wrong_arg)), "Unexpected probe minimum")

    # Older saved verdicts predate saw_byte. Where present, ensure its
    # summary cannot hide a write to the return register.
    if ("setne", "cl") in socket:
        clobber = socket.copy()
        load = clobber.index(("movzx", "edx,BYTE PTR [rbp+0x28]"))
        clobber[load] = ("movzx", "eax,BYTE PTR [rbp+0x28]")
        reject(lambda: list(paths(clobber)), "Unexpected saw_byte update")

    # A correct invocation does not help if the guard loads the first spill.
    unused = generic.copy()
    pre, post = [i for i, ins in enumerate(generic) if ins == ("call", BUDGET)]
    require(generic[pre + 2][1].startswith("rax,QWORD PTR [rbp-") and
            generic[post + 2][1].startswith("rax,QWORD PTR [rbp-"), "Unexpected result reload")
    unused[post + 2] = generic[pre + 2]
    yield "unused", list(paths(unused))

    # Preserve both observations and the tested value. Reverse the decision.
    reversed_test = socket.copy()
    _, post = [i for i, ins in enumerate(socket) if ins == ("call", BUDGET)]
    op, dest = socket[post + 3]
    require(op == "jne", "Unexpected socket guard")
    reversed_test[post + 3] = ("je", dest)
    yield "reversedTest", list(paths(reversed_test))
