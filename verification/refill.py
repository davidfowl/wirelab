"""Extract deadline observations from the two x86-64 Phase::input bodies.

Phase::input makes every read of a request, through a callback. This is a
deliberately restricted executor for the native Rattle hello build. Calls have
specified ABI summaries. Only successful reads are in scope. Both arms of an
unknown comparison are explored, and a value it cannot follow is unknown.
Unsupported stores, branches, callees or results stop extraction.
"""
from dataclasses import dataclass, field
import re
import subprocess

INPUT = "http11::phase::impl-Phase-T-2::input"
# Calls Phase::input again after a pause of the process, and hands on its result.
AGAIN = "http11::phase::impl-Phase-T-2::through_pauses"
BUDGET = "http11::phase::impl-Budget::remaining"
ELAPSED = "std::time::instant::impl-Instant::elapsed"
MINIMUM = "core::lang::rust::integers::impl-u64::min"
TIMEOUT = "http11::phase::impl-TimedRead-for-TcpStream::read_timeout"
TAKE = "core::mem::take"
INTO = "core::convert::impl-Into-U-for-T::into"
# Whatever takes bytes from a connection. Each server function that does so
# is a callback for Phase::input, or reads after the last request.
READS = re.compile(r"_read|std::io::buf_reader::impl-(BufRead|Read)-for-BufReader-R::(fill_buf|read)")
READERS = re.compile(
    r"http11::(phase::impl-BufRead-for-Phase-T::fill_buf::closure-\d+::FnMut::call_mut"
    r"|request_body::impl-Source-for-(Intake|Phase)-T::direct::closure-\d+::FnMut::call_mut"
    r"|room::impl-Intake-a-T::fill_socket::closure-\d+::FnMut::call_mut"
    r"|phase::finish_output|server_handoff::.*)")
OK, ERROR = 0xff, 1  # the first byte of an io::Result, and a simple error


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
            if target != "rax" and "PTR" not in args:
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
    number: int  # 0 stands for the armed timeout minus the wait
    # None denotes the full result. True denotes a Boolean equality-to-zero.
    when_zero: bool | None = None


# Fields of Phase. Its budget occupies the bytes from 16 up to 40.
READER, LIMIT, PATIENCE = Address("phase", 8), Address("phase", 16), Address("phase", 48)
# The timeout the socket has now, in nanoseconds, or zero if unknown.
ARMED = Address("phase", 64)
FLAGS = {0: "timed_out", 40: "saw_byte", 41: "expired", 56: "ready", 72: "read_error", 73: "ended"}
CAP, WAIT, SET = "patience", "min(remaining, patience)", "armed"
KEPT = ("rbx", "rbp", "rsp", "r12", "r13", "r14", "r15")


def entry():
    # The arguments are the phase and a borrowed callback. The generic body
    # also has a table of the functions that its type parameter selects.
    return {"rdi": Address("phase"), "rsi": Address("callback"), "rdx": Address("code"),
            "r10": Address("table"), "rsp": Address("stack")}


@dataclass
class State:
    regs: dict = field(default_factory=entry)
    memory: dict = field(default_factory=dict)
    flags: tuple = (None, None)
    trace: tuple = ()
    samples: int = 0
    read: bool = False
    # Whether a wait was computed and the socket does not have it yet.
    due: bool = False
    visited: frozenset = frozenset()

    def fork(self):
        return State(self.regs.copy(), self.memory.copy(), self.flags, self.trace,
                     self.samples, self.read, self.due, self.visited)


NAMES = {}
for r in "abcd":
    NAMES |= {f"r{r}x": (f"r{r}x", 8), f"e{r}x": (f"r{r}x", 4), f"{r}l": (f"r{r}x", 1)}
for r in ("si", "di", "bp", "sp"):
    NAMES |= {f"r{r}": (f"r{r}", 8), f"e{r}": (f"r{r}", 4), f"{r}l": (f"r{r}", 1)}
for r in range(8, 16):
    NAMES |= {f"r{r}": (f"r{r}", 8), f"r{r}d": (f"r{r}", 4), f"r{r}b": (f"r{r}", 1)}


def location(state, operand):
    """A register or an address, and a width. An unknown address is None."""
    if operand in NAMES:
        return NAMES[operand]
    m = re.fullmatch(r"(?:(QWORD|DWORD|BYTE) PTR )?\[(\w+)([+-]0x[0-9a-f]+)?(\+\w+\*\d)?\]", operand)
    require(m, f"Unsupported operand {operand}")
    base = state.regs.get(m[2])
    known = isinstance(base, Address) and not m[4]
    where = Address(base.base, base.offset + int(m[3] or "0", 0)) if known else None
    return where, {"QWORD": 8, "DWORD": 4, "BYTE": 1, None: 8}[m[1]]


def value(state, operand):
    if operand.startswith("0x"):
        return int(operand, 16)
    where, width = location(state, operand)
    if isinstance(where, str):
        v = state.regs.get(where)
    elif where is None:
        return None
    elif (where, width) == (READER, 8):
        return Address("reader")
    elif (where, width) == (PATIENCE, 8):
        return CAP
    elif (where, width) == (ARMED, 8):
        return state.memory.get((ARMED, 8), SET)
    elif where.base in ("code", "table"):
        return Address(where.base + " entry" if where.base == "table" else "code")
    elif where.base == "table entry":
        return Address("table entry")
    else:
        v = next((v for (at, size), v in state.memory.items() if at == where and size >= width), None)
    if isinstance(v, int):
        return v % (1 << (8 * width))
    if isinstance(v, Sample) and v.when_zero is not None:
        return v  # zero or one, at any width
    return v if width == 8 else None


def store(state, operand, v):
    where, width = location(state, operand)
    if isinstance(where, str):
        # Writing a byte keeps the other seven, and four bytes clear the rest.
        state.regs[where] = v if width >= 4 or (isinstance(v, Sample) and v.when_zero is not None) else None
        return
    require(where is not None, f"Unresolved write {operand}")
    if (where, width) == (ARMED, 8):
        # Forget it before asking the socket, and keep it only afterwards.
        require(v == 0 or v == WAIT and not state.due, "Remembers a timeout the socket may not have")
    elif where.base == "phase":
        require(width == 1 and where.offset in FLAGS, "Write aliases phase budget")
    else:
        require(where.base == "stack", f"Unsupported store {where}")
    for old, n in list(state.memory):
        if old.base == where.base and old.offset < where.offset + width and where.offset < old.offset + n:
            del state.memory[old, n]
    state.memory[where, width] = v


# These helpers cannot modify the phase or the caller's spills under the ABI
# assumptions in evidence/REFILL.md.
HELPERS = {
    "_table_0", "std::io::buf_reader::impl-BufReader-R-2::buffer",
    "core::slice::ends::impl-RefSlice-a-T::is_empty",
    "std::io::buf_reader::impl-BufReader-R-2::get_ref",
    "core::time::impl-Duration::from_nanos", "std::io::error::impl-Error::kind",
    "core::result::Result::impl-Drop::drop", "alloc::vec::impl-Drop-for-Vec-T-A::drop",
    "heap::alloc::impl-Allocator-for-Heap::deallocate",
}


def call(state, target):
    regs, result = state.regs, None
    first, second, out = (regs.get(r) for r in ("rdi", "rsi", "r11"))
    through = None
    if target == "rax":
        through = regs.get("rax")
    elif "PTR" in target:
        through = value(state, target)
    if target == BUDGET:
        require(first == LIMIT, "Sample uses a different budget")
        state.samples += 1
        result = Sample(state.samples)
        state.trace += (f".observe {state.samples}",)
    elif through == Address("code"):
        # The callback reads into the buffer that this phase borrows.
        require(not state.read, "Multiple refills on one path")
        require(not state.due, "Reads without setting its timeout")
        require(first == Address("callback") and isinstance(second, Address) and second.base == "stack"
                and state.memory.get((second, 8)) == Address("reader"), "Different buffer")
        state.read = True
        state.trace += (".refill",)
        result = OK
    elif through == Address("table entry") or target == TIMEOUT:
        require(not state.read, "Timeout set after refill")
        state.due = False
    elif target == MINIMUM:
        require(not state.read and (first, second) == (Sample(1), CAP), "Unexpected minimum")
        state.due, result = True, WAIT
    elif target == TAKE:
        require(first == Address("phase", 56) and isinstance(out, Address) and out.base == "stack", "Unexpected take")
        state.memory[first, 1] = 0
        state.memory[out, 1] = None
    elif target == INTO:
        require(isinstance(out, Address) and out.base == "stack", "Unexpected error")
        state.memory[out, 8] = ERROR
    else:
        require(target in HELPERS, f"Unexpected callee {target}")
        if target == "_table_0":
            result = Address("table")  # filled in on first use
    state.regs = {r: v for r, v in regs.items() if r in KEPT}
    state.regs["rax"] = result
    state.flags = (None, None)


def holds(state, condition):
    """True, False, or None if unknown. A clock sample gives itself."""
    left, right = state.flags
    if isinstance(left, int) and isinstance(right, int):
        return {"e": left == right, "ne": left != right, "ae": left >= right, "be": left <= right}.get(condition)
    if {left, right} == {SET, WAIT} and condition in ("e", "ne"):
        return Sample(0, condition == "e")
    if isinstance(left, Sample) and right == 0 and condition in ("e", "ne"):
        # A full sample is zero when it is zero, a Boolean when it is false.
        return Sample(left.number, (not left.when_zero) == (condition == "e"))
    return None


def step(state, op, args):
    if op == "call":
        return call(state, args)
    if op in ("push", "pop"):
        sp = state.regs["rsp"]
        if op == "push":
            state.regs["rsp"] = Address("stack", sp.offset - 8)
            store(state, "QWORD PTR [rsp]", state.regs.get(args))
        else:
            state.regs[args] = value(state, "QWORD PTR [rsp]")
            state.regs["rsp"] = Address("stack", sp.offset + 8)
        return
    dst, *rest = args.split(",")
    src = rest[0] if rest else None
    if op in ("mov", "movzx", "movabs"):
        store(state, dst, value(state, src))
    elif op == "lea":
        store(state, dst, None if src.startswith("[rip+") else location(state, src)[0])
    elif op == "test":
        require(dst == src, "Unexpected test operands")
        state.flags = (value(state, dst), 0)
    elif op == "cmp":
        state.flags = (value(state, dst), value(state, src))
    elif op in ("sete", "setne"):
        v = holds(state, op[3:])
        store(state, dst, int(v) if isinstance(v, bool) else v)
    elif op.startswith("cmov"):
        if state.flags in ((Sample(1), CAP), (CAP, Sample(1))):
            # Inlined unsigned min(remaining, patience).
            require(not state.read and (op, *state.flags, value(state, dst), value(state, src)) in (
                ("cmovbe", Sample(1), CAP, CAP, Sample(1)), ("cmova", Sample(1), CAP, Sample(1), CAP)),
                "Unexpected minimum")
            state.due = True
            store(state, dst, WAIT)
            return
        taken = holds(state, op[4:])
        if taken is not False:
            store(state, dst, value(state, src) if taken is True else None)
    elif op in ("sub", "add", "imul", "shr", "xor", "or", "mul"):
        v, a, b = None, value(state, dst), value(state, src) if src else None
        if op in ("sub", "add"):
            sign = -1 if op == "sub" else 1
            if isinstance(a, Address) and a.base == "stack" and isinstance(b, int):
                v = Address("stack", a.offset + sign * b)
            elif isinstance(a, int) and isinstance(b, int):
                v = (a + sign * b) % (1 << 64)
        elif op == "xor" and dst == src:
            v = 0
        if op == "mul":
            state.regs["rax"] = state.regs["rdx"] = None
        else:
            store(state, dst, v)
        state.flags = (None, None)
    else:
        raise ValueError(f"Unexpected instruction {op} {args}")


def paths(code):
    pending = [(0, State())]
    while pending:
        pc, state = pending.pop()
        while True:
            require(pc not in state.visited, "Cyclic branch")
            state.visited |= {pc}
            op, arg = code[pc]
            if op == "ret":
                require(state.regs["rsp"] == Address("stack"), "Unbalanced stack")
                if state.read:
                    tag = state.regs.get("rax")
                    require(isinstance(tag, int) and tag % 256 in (OK, ERROR), f"Unknown return discriminant {tag}")
                    flagged = state.memory.get((Address("phase"), 1)) == 1
                    result = ".publish" if tag % 256 == OK else ".timeout" if flagged else ".error"
                    yield state.trace + (result,)
                break
            if arg == "_overflow":
                if op == "call":
                    break
                require(op in ("jl", "je"), f"Unexpected branch {op}")
                pc += 1  # returning paths only
                continue
            if op.startswith("j"):
                require(isinstance(arg, int), "Nonlocal branch")
                if op == "jmp":
                    pc = arg
                    continue
                require(op in ("je", "jne"), f"Unexpected branch {op}")
                verdict = holds(state, op[1:])
                for taken in (False, True):
                    if isinstance(verdict, bool) and verdict != taken:
                        continue
                    other = state.fork()
                    if isinstance(verdict, Sample):
                        live = verdict.when_zero != taken
                    if isinstance(verdict, Sample) and verdict.number == 0:
                        other.due &= live  # equal, so the socket has it
                    elif isinstance(verdict, Sample):
                        other.trace += (f".guard {verdict.number} {str(live).lower()}",)
                    pending.append((arg if taken else pc + 1, other))
                break
            step(state, op, arg)
            pc += 1


def check_call_sites(binary, table):
    """Find every server function that reads a connection, and who reads through Phase::input."""
    inputs = {pc for pc, (_, name) in table.items() if name == INPUT}
    again = {pc for pc, (_, name) in table.items() if name == AGAIN}
    callers = {pc: set() for pc in inputs | again}
    for pc, (size, name) in table.items():
        if not name.startswith("http11::"):
            continue
        listing = subprocess.check_output([
            "objdump", "-d", "-Mintel", "--no-show-raw-insn", "--start-address=" + hex(pc),
            "--stop-address=" + hex(pc + size), binary], text=True)
        for target in re.findall(r"\b(?:call|jmp)\s+([0-9a-f]+)\s+<", listing):
            target = int(target, 16)
            if target in callers and name not in (INPUT, AGAIN + ".thunk"):
                callers[target].add(name)
            elif target in table and READS.fullmatch(table[target][1]):
                require(READERS.fullmatch(name), f"Unexpected reader {name}")
    # The compiler may keep that step as a function or put it into its callers.
    beyond = {name for pc in again for name in callers[pc]}
    reached = [callers[pc] | (beyond if AGAIN in callers[pc] else set()) for pc in inputs]
    require(len(inputs) == 2 and all(any("Intake" in name for name in names) for names in reached),
            "Expected a caller for both Phase::input bodies")


def bodies(binary, table):
    """The generic body, which finds its functions in a table, and the socket's."""
    code = [decode(binary, table, pc) for pc, (_, name) in table.items() if name == INPUT]
    [generic] = [c for c in code if ("call", MINIMUM) in c]
    [socket] = [c for c in code if ("call", TIMEOUT) in c]
    return {"Generic": generic, "Socket": socket}


def extract(binary):
    table = symbols(binary)
    check_call_sites(binary, table)
    [budget] = [pc for pc, (_, name) in table.items() if name == BUDGET]
    clock(decode(binary, table, budget))
    result = {label: list(paths(code)) for label, code in bodies(binary, table).items()}
    require(all(result.values()), "No modeled successful refills")
    return result


def controls(binary):
    """Perturb decoded instructions, separately from the compiled mutation."""
    table = symbols(binary)
    [helper] = [decode(binary, table, pc) for pc, (_, name) in table.items() if name == BUDGET]
    code = bodies(binary, table)
    generic, socket = code["Generic"], code["Socket"]

    def reject(message, original, index, *instruction):
        changed = original.copy()
        changed[index] = instruction
        try:
            clock(changed) if original is helper else list(paths(changed))
        except ValueError as e:
            if message not in str(e):
                raise
        else:
            raise ValueError(f"Failed control: {message}")

    def samples(code):
        return [i for i, ins in enumerate(code) if ins == ("call", BUDGET)]

    reject("deadline arithmetic", helper, helper.index(("jb", 28)), "ja", 28)
    pre, post = samples(socket)
    require(socket[post - 1] == ("lea", "rdi,[rbx+0x10]"), "Unexpected budget argument")
    # Pass a different address on the second call.
    reject("different budget", socket, post - 1, "lea", "rdi,[rbx+0x18]")
    # Move the flag of a late read into the last byte of the budget.
    flag = socket.index(("mov", "BYTE PTR [rbx],0x1"), post)
    reject("Write aliases phase budget", socket, flag, "mov", "BYTE PTR [rbx+0x27],0x1")
    # Wait for the patience alone, or for a constant.
    reject("Unexpected minimum", socket, socket.index(("cmovbe", "rcx,rdx")), "cmova", "rcx,rdx")
    reject("Unexpected minimum", generic, generic.index(("call", MINIMUM)) - 1, "mov", "esi,0x1")
    # Hand the callback a buffer that is not this phase's.
    [refill] = [i for i, (op, arg) in enumerate(socket) if op == "call" and "PTR" in arg]
    [spill] = [i for i in range(refill) if socket[i] == ("mov", "QWORD PTR [rsp+0x30],rdx") and i > refill - 5]
    reject("Different buffer", socket, spill, "mov", "QWORD PTR [rsp+0x30],rax")
    # Skip the timeout whatever the socket has, or remember the wrong one.
    [same] = [i + 1 for i, ins in enumerate(socket) if ins == ("cmp", "rdx,rcx") and socket[i + 1][0] == "je"]
    reject("Reads without setting its timeout", socket, same, "jmp", socket[same][1])
    keep = socket.index(("mov", "QWORD PTR [rbx+0x40],rcx"))
    reject("Remembers a timeout", socket, keep, "mov", "QWORD PTR [rbx+0x40],rdx")
    # Remember it before the socket has accepted it.
    reject("Remembers a timeout", socket, socket.index(("mov", "QWORD PTR [rbx+0x40],0x0")), "mov", "QWORD PTR [rbx+0x40],rcx")

    # A correct invocation does not help if the guard loads the first spill.
    unused = generic.copy()
    pre, post = samples(generic)
    require(generic[pre + 2][1].startswith("rax,QWORD PTR [rbp-") and
            generic[post + 2][1].startswith("rax,QWORD PTR [rbp-"), "Unexpected result reload")
    unused[post + 2] = generic[pre + 2]
    yield "unused", list(paths(unused))

    # Preserve both observations and the tested value. Reverse the decision.
    reversed_test = socket.copy()
    pre, post = samples(socket)
    op, dest = socket[post + 3]
    require(op == "jne", "Unexpected socket guard")
    reversed_test[post + 3] = ("je", dest)
    yield "reversedTest", list(paths(reversed_test))
