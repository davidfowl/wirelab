"""Read the unsigned final comparison in all three Blood switch specializations."""
from collections import Counter
import re


def comparison(modules):
    bodies = [body for text in modules.values() for body in re.findall(
        r"^define [^\n]*@blood\$wire_wire\.switch_exchange_[a-f0-9]+\$[^\n]*\n.*?^}", text, re.M | re.S)]
    clocks = []
    operators = set()
    for body in bodies:
        # One slot holds the deadline. It is written once, then read for the
        # send, the reply and the last comparison.
        slot, = re.findall(r"  store i64 %r_1, ptr (%slot_\d+), align 8\n", body)
        uses = [line.strip() for line in body.splitlines() if re.search(slot + r"\b", line)]
        reads = [re.fullmatch(r"(%r_\d+) = load i64, ptr " + slot + ", align 8", line) for line in uses[2:]]
        if (uses[:2] != [f"{slot} = alloca i64, align 8", f"store i64 %r_1, ptr {slot}, align 8"]
                or len(reads) != 3 or not all(reads)):
            raise ValueError("deadline slot changed")
        sending, reading, last = (read[1] for read in reads)
        for callee, operand in (("deadline", "%r_0"), ("transmit", sending), ("accept_switch", reading)):
            call, = [line for line in body.splitlines() if "@blood$wire_wire." + callee + "_" in line]
            if not re.search(rf"\bi64 {operand}\b", call) or (callee == "deadline" and "%r_1 = call fastcc i64" not in call):
                raise ValueError(f"unexpected input to {callee}")
        # Read the predicate instead of assuming strict expiry. Check the
        # local branch direction into the shared cancellation/expiry flag.
        test, = re.finditer(
            r"\nbb_\d+:\n  (?P<now>%r_\d+) = call fastcc i64 @blood\$(?P<clock>std\.sys\.Clock\.Live|checks_checks\.SwitchClock)_[^\n]+\n"
            rf"  {last} = load i64, ptr {slot}, align 8\n"
            rf"  (?P<bit>%r_\d+) = icmp (?P<op>uge|ugt) i64 (?P=now), {last}\n"
            r"  br i1 (?P=bit), label %(?P<yes>bb_\d+), label %(?P<no>bb_\d+)\n(?P=yes):\n  br label %(?P<set>bb_\d+)\n", body)
        clocks.append(test["clock"])
        op = test["op"]
        flags = [re.findall(rf"\n{block}:\n  (%bz8_\d+) = zext i1 {value} to i8\n  store i8 \1, ptr (%slot_\d+), align 1\n"
                            r"  br label %(bb_\d+)\n", body) for block, value in ((test["set"], "true"), (test["no"], "false"))]
        if any(len(found) != 1 for found in flags) or flags[0][0][1:] != flags[1][0][1:]:
            raise ValueError("unexpected timeout flag")
        _, flag, join = flags[0][0]
        end = re.search(rf"\n{join}:\n  (%r_\d+)\.b8 = load i8, ptr {flag}, align 1,[^\n]*\n  \1 = trunc i8 \1\.b8 to i1\n"
                        r"  br i1 \1, label %(bb_\d+), label %(bb_\d+)\n", body)
        if not end or not re.search(rf"\n{end[2]}:\n(?:(?!\nbb_).)*@blood\$std\.sys\.io_of\$[^\n]+i32 110,", body, re.S):
            raise ValueError("unexpected timeout path")
        operators.add(op)
    if Counter(clocks) != {"std.sys.Clock.Live": 2, "checks_checks.SwitchClock": 1} or len(operators) != 1:
        raise ValueError("inconsistent clock specializations")
    return operators.pop()
