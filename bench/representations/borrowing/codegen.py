"""Count native symbol bytes and resolved call sites without retaining raw disassembly."""
import argparse
import csv
from pathlib import Path
import re
import subprocess
import sys

METHODS = ["read_fields", "bounded_line", "scan_line", "parse_field", "handle_field"]


def measure(binary, *, names=METHODS):
    sizes = subprocess.check_output(["size", binary], text=True).splitlines()
    symbols = subprocess.check_output(["nm", "-S", binary], text=True)
    pattern = r"blood\$wire_wire\.(" + "|".join(names) + r")_[a-f0-9]+\$[a-f0-9]+"
    rows = re.findall(r"^\w+ (\w+) [tT] " + pattern + "$", symbols, re.MULTILINE)
    methods = {method: int(size, 16) for size, method in rows}
    if len(methods) != len(rows) or not {"read_fields", "bounded_line"} <= methods.keys():
        raise ValueError("Check compiler version and release symbols")
    listing = subprocess.check_output(["objdump", "-d", "--no-show-raw-insn", binary], text=True)
    sections = re.split(r"(?m)^[a-f0-9]+ <", listing)
    caller, = [section for section in sections if section.startswith("blood$wire_wire.read_fields_")]
    calls = re.findall(r"\bcall\s+[0-9a-f]+ <" + pattern + ">", caller)
    return [int(sizes[1].split()[0]), *(methods.get(m, 0) for m in names),
            *(calls.count(m) for m in names[1:])]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "text", *METHODS, *("calls_" + m for m in METHODS[1:])])
    for build in ["before", "direct", "helper"]:
        writer.writerow([build, *measure(args.output / build / "blood")])
