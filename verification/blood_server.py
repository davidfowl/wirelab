"""Decode only the Boolean control flow emitted for Blood's server gate."""
import re
from verification.blood_grant import definitions, TEMPLATES


# Every accepted load is immediately truncated and consumed within the
# block. No SSA value or pointer can escape to another block.
LOAD = (r"  (%r_\d+)\.b8 = load i8, ptr %slot_(\d+), align 1, !range !\{i8 0, i8 2\}, !noundef !\{\}\n"
        r"  \1 = trunc i8 \1\.b8 to i1\n")


def decode(block):
    # Dead select generated for a unit-valued expression.
    block = re.sub(r"^  %r_\d+ = select i1 true, i8 0, i8 0\n", "", block, count=1)
    if match := re.fullmatch(r"  br label %bb_(\d+)\n", block):
        return f".jump {match[1]}"
    if match := re.fullmatch(r"  ret i1 (true|false)\n", block):
        return f".answer {match[1]}"
    if match := re.fullmatch(LOAD + r"  ret i1 \1\n", block):
        return f".read {match[2]}"
    if match := re.fullmatch(LOAD + r"  br i1 \1, label %bb_(\d+), label %bb_(\d+)\n", block):
        return f".branch {match[2]} {match[3]} {match[4]}"
    if match := re.fullmatch(r"  (%bz8_\d+) = zext i1 (true|false) to i8\n"
                             r"  store i8 \1, ptr %slot_(\d+), align 1\n"
                             r"  br label %bb_(\d+)\n", block):
        return f".store {match[3]} {match[2]} {match[4]}"
    raise ValueError("Unknown Blood server gate block: " + block)


def graph(definition):
    if definition[1] not in ("hidden", "internal", "available_externally"):
        raise ValueError("Unknown server gate linkage")
    args = ", ".join(f"i1 noundef %arg_{i}" for i in range(8))
    prefix = [f"define {definition[1]} fastcc noundef i1 @blood$wire_wire.server_handoff_gate"
              f"${definition[2]}({args}) align 64 #0 {{", "entry_alloca:"]
    for i in range(12):
        kind = "{}" if i in (9, 10) else "i8"
        prefix.append(f"  %slot_{i} = alloca {kind}, align 1")
    for i in range(8):
        prefix.extend([f"  %arg_{i}.z8 = zext i1 %arg_{i} to i8",
                       f"  store i8 %arg_{i}.z8, ptr %slot_{i}, align 1"])
    prefix.append("  br label %bb_0")
    entry = "\n".join(prefix) + "\n"
    code = definition[0]
    if not code.startswith(entry) or not code.endswith("}\n"):
        raise ValueError("Unknown server gate entry")
    blocks = re.split(r"^bb_(\d+):\n", code[len(entry):-2], flags=re.M)
    if blocks[0] or len(blocks) < 3 or len(blocks) > 129:
        raise ValueError("Bad gate block list")
    result = []
    for index, block in zip(blocks[1::2], blocks[2::2], strict=True):
        if index != str(len(result)) or re.search(r"%slot_(?![0-8],|11,)", block):
            raise ValueError("Unexpected gate slot or label")
        result.append(decode(block))
    return result


def extract(modules, name):
    symbol, helpers = definitions(modules, "server_handoff_gate")
    instructions = graph(helpers[0])
    if any(graph(body) != instructions for body in helpers[1:]):
        raise ValueError("Inconsistent Blood server decisions")
    _, callers = definitions(modules, "classify_switch")
    site = (TEMPLATES / "classify_switch_call.template").read_text().replace("$HASH", "$" + symbol)
    call = "call fastcc i1 @blood$wire_wire.server_handoff_gate$" + symbol + "("
    if any(body[0].count(site) != 1 or body[0].count(call) != 1 for body in callers):
        raise ValueError("Unexpected Blood server handoff call")
    print(f"Decoded {len(instructions)} blocks, checked {len(callers)} classifier definition(s)")
    rows = [f"  | {i} => some ({op})" for i, op in enumerate(instructions)]
    return "\n".join(["import BloodServerIR", "open BloodServerIR",
                      f"def {name} : Graph", *rows, "  | _ => none", ""])
