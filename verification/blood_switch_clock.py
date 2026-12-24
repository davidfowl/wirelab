"""Read the unsigned final comparison in all three Blood switch specializations."""
from collections import Counter
import re


def comparison(modules):
    bodies = [body for text in modules.values() for body in re.findall(
        r"^define [^\n]*@blood\$wire_wire\.switch_exchange_[a-f0-9]+\$[^\n]*\n.*?^}", text, re.M | re.S)]
    clocks = []
    operators = set()
    for body in bodies:
        clock, = re.findall(r"%r_21 = call fastcc i64 @blood\$(std\.sys\.Clock\.Live|checks_checks\.SwitchClock)_", body)
        clocks.append(clock)
        slot, = re.findall(r"%r_22 = load i64, ptr (%slot_\d+), align 8", body)
        uses = [line.strip() for line in body.splitlines() if re.search(slot + r"\b", line)]
        if uses != [f"{slot} = alloca i64, align 8", f"store i64 %r_1, ptr {slot}, align 8",
                    *(f"%r_{i} = load i64, ptr {slot}, align 8" for i in (8, 14, 22))]:
            raise ValueError("deadline slot changed")
        for callee, operand in (("deadline", "i64 %r_0"), ("transmit", "i64 %r_8"), ("accept_switch", "i64 %r_14")):
            call, = [line for line in body.splitlines() if "@blood$wire_wire." + callee + "_" in line]
            if operand not in call or (callee == "deadline" and "%r_1 = call fastcc i64" not in call):
                raise ValueError(f"unexpected input to {callee}")
        # Read the predicate instead of assuming strict expiry. Check the
        # local branch direction into the shared cancellation/expiry flag.
        op, = re.findall(
            r"bb_14:\n  %r_21 = call fastcc i64 [^\n]+\n  %r_22 = load i64, ptr %slot_\d+, align 8\n"
            r"  %r_23 = icmp (uge|ugt) i64 %r_21, %r_22\n"
            r"  br i1 %r_23, label %bb_15, label %bb_16\nbb_15:\n  br label %bb_12\n", body)
        flag, = re.findall(r"bb_12:\n  %bz8_7 = zext i1 true to i8\n  store i8 %bz8_7, ptr (%slot_\d+), align 1\n"
                           r"  br label %bb_17\n", body)
        if (f"bb_16:\n  %bz8_8 = zext i1 false to i8\n  store i8 %bz8_8, ptr {flag}, align 1\n"
                f"  br label %bb_17\nbb_17:\n  %r_26.b8 = load i8, ptr {flag}, align 1," not in body
                or "  %r_26 = trunc i8 %r_26.b8 to i1\n  br i1 %r_26, label %bb_18, label %bb_19" not in body
                or not re.search(r"@blood\$std.sys.io_of\$[^\n]+i32 110,", body.split("bb_18:\n")[1].split("bb_19:\n")[0])):
            raise ValueError("unexpected timeout path")
        operators.add(op)
    if Counter(clocks) != {"std.sys.Clock.Live": 2, "checks_checks.SwitchClock": 1} or len(operators) != 1:
        raise ValueError("inconsistent clock specializations")
    return operators.pop()
