"""Read one compiled method body, by instruction, variable and branch.

The library is built with runtime-async (#283). An async method keeps its own
body, its variables are ordinary locals and each await is one call to
System.Runtime.CompilerServices.AsyncHelpers.Await. We trust that call to
return only after its operand completes, and to rethrow its failure.
runtime_await/check.py tests that on the pinned runtime.
"""
import json
from pathlib import Path
import re
import subprocess

INSPECT = Path(__file__).resolve().parent / "inspect/bin/Release/net11.0/Inspect.dll"
AWAIT = "System.Runtime.CompilerServices.AsyncHelpers::"
TASK = "System.Threading.Tasks.Task"
VALUE_TASK = "System.Threading.Tasks.ValueTask"


class Body:
    def __init__(self, assembly, *command, inspect=None):
        self.data = json.loads(subprocess.check_output(
            ["dotnet", str(inspect or INSPECT), *command, str(assembly)], timeout=60))
        self.name = command[0] if command else "Session"
        self.raw = bytes.fromhex(self.data["bytes"])
        self.rows = self.data["rows"]
        self.by_pc = {r["start"]: i for i, r in enumerate(self.rows)}
        self.roots = set(self.data.get("roots", ()))

    def only(self, symbol, op=None):
        found = [i for i, r in enumerate(self.rows) if r["symbol"] == symbol and op in (None, r["name"])]
        if len(found) != 1:
            raise ValueError(f"{self.name}: expected one {symbol}, found {len(found)}")
        return found[0]

    def token(self, i, symbol):
        row = self.rows[i]
        if row["symbol"] != symbol or row["end"] != row["start"] + 5:
            raise ValueError(f"{self.name}: expected {symbol} at {row['start']}")
        return list(self.raw[row["start"] + 1:row["end"]])

    def number(self, i):
        """The integer that an ldc instruction pushes."""
        row = self.rows[i]
        short = re.fullmatch(r"ldc\.i4\.(m1|\d)", row["name"])
        if short:
            return -1 if short[1] == "m1" else int(short[1])
        if row["name"] not in ("ldc.i4", "ldc.i4.s"):
            raise ValueError(f"{self.name}: expected a constant at {row['start']}")
        return int.from_bytes(self.raw[row["start"] + 1:row["end"]], "little", signed=True)

    def slot(self, variable):
        """The one index behind a typed variable, as in 'System.Int32 status'."""
        found = set()
        for r in self.rows:
            if r["slot"] == variable:
                digit = re.search(r"\.(\d)$", r["name"])
                found.add(int(digit[1]) if digit else self.raw[r["end"] - 1] if r["name"].endswith(".s") else -1)
        if len(found) != 1 or -1 in found:
            raise ValueError(f"{self.name}: expected one slot for {variable}")
        return found.pop()

    def writes(self, variable):
        """Every store to a variable, and every place that takes its address."""
        return [i for i, r in enumerate(self.rows) if r["slot"] == variable
                and r["name"].startswith(("stloc", "starg", "ldloca", "ldarga"))]

    def match(self, i, text):
        """Match consecutive instructions, one per line, and reject an entry from outside.

        The operand is a member, a string, a typed variable or an integer.
        Without one only the opcode is compared, and * accepts any opcode
        where Lean is the one to judge it. ldloc, ldarg and stloc stand
        for all their encodings, and ldc for every Int32 constant. An await
        line names the type of the task it waits for.
        """
        lines = [line.strip() for line in text.strip().splitlines()]
        block = self.rows[i:i + len(lines)]
        if i < 0 or len(block) != len(lines):
            raise ValueError(f"{self.name}: the block does not fit")
        for j, (row, line) in enumerate(zip(block, lines), i):
            op, _, operand = line.partition(" ")
            if op == "await":
                symbol = row["symbol"] or ""
                if row["name"] != "call" or not symbol.startswith(AWAIT) or not symbol.endswith(f"({operand})"):
                    raise ValueError(f"{self.name}: expected {line} at {row['start']}, found {row['name']} {symbol}")
                continue
            name = row["name"]
            if op in ("ldloc", "stloc", "ldarg", "ldloca"):
                name = name.split(".")[0]
            elif op == "ldc":
                name = "ldc" if name.startswith("ldc.i4") else name
            if op not in (name, '*'):
                raise ValueError(f"{self.name}: expected {line} at {row['start']}, found {row['name']}")
            if operand:
                actual = str(self.number(j)) if op == "ldc" else row["symbol"] if row["symbol"] is not None else row["slot"]
                if actual != operand:
                    raise ValueError(f"{self.name}: expected {line} at {row['start']}, found {actual}")
        self.closed(block[0]["start"], block[-1]["end"])
        return block

    def closed(self, start, end):
        """No handler starts inside [start, end), and no outside branch enters past its first byte."""
        inside = any(start < r < end for r in self.roots) or any(
            start < t < end for r in self.rows if not start <= r["start"] < end for t in r["targets"])
        if inside:
            raise ValueError(f"{self.name}: another path enters {start} to {end}")

    def code(self, start, end):
        if start not in self.by_pc or (end != len(self.raw) and end not in self.by_pc):
            raise ValueError(f"{self.name}: unaligned block")
        self.closed(start, end)
        return list(self.raw[start:end])


def write(path, namespace, values):
    with Path(path).open("w") as out:
        print("namespace", namespace, file=out)
        for name, value in values.items():
            if isinstance(value, bool):
                print(f"def {name} : Bool := {str(value).lower()}", file=out)
                continue
            kind = "Nat" if isinstance(value, int) else (
                "List (Nat × List Nat)" if value and isinstance(value[0], tuple) else "List Nat")
            print(f"def {name} : {kind} := {value}", file=out)
        print("end", namespace, file=out)
