"""Extract the .NET Upgrade quota and compare resets in all three public APIs."""
import json
import subprocess

from conformance import handoff, server_handoff
from verification.switch_path import INSPECT


def inspect(command, assembly):
    return json.loads(subprocess.check_output(["dotnet", INSPECT, command, assembly]))


def block(data):
    code = bytes.fromhex(data["bytes"])
    rows = data["rows"]
    [split] = [r for r in rows if r["symbol"] ==
               "System.MemoryExtensions::SpanSplitEnumerator`1 Split[Char](System.ReadOnlySpan`1[System.Char], Char)"]
    offset = split["start"] - 3
    here = {r["start"] - offset: r for r in rows}
    field = "Wire+Negotiation::Int32 emptyProtocols"
    if (offset not in (0, 7) or code[offset:offset+3] != bytes([3, 31, 44])
            or data["locals"][9] != "System.Int32"
            or data["handlers"] != [dict(kind="Finally", TryOffset=offset+17, TryLength=348,
                                          HandlerOffset=offset+365, HandlerLength=14)]):
        raise ValueError("Unexpected Upgrade loop layout")
    if ([p for p, r in here.items() if r["symbol"] == field] != ([-5] if offset else []) + [122, 133]
            or [p for p, r in here.items() if r["name"] == "ldarg.0"] !=
            ([-7] if offset else []) + [120, 121, 329, 330]):
        raise ValueError("Unexpected counter or receiver access")
    # There must be no other entry into the counter update or its throw path.
    if (any(t < offset or offset+111 < t < offset+153 for r in rows for t in r["targets"])
            or code[offset+111:offset+113] != bytes([18, 3])
            or here[113]["symbol"] != "System.ReadOnlySpan`1[System.Char]::Boolean get_IsEmpty()"
            or here[118]["name"] != "brfalse.s" or here[118]["targets"] != [offset+153]
            or here[142]["targets"] != [offset+351]
            or here[147]["symbol"] != "System.IO.InvalidDataException::Void .ctor()"
            or here[341]["symbol"] != "UpgradeTable::Int32 Step(Int32, Int32)"
            or here[353]["symbol"] != "System.MemoryExtensions+SpanSplitEnumerator`1[System.Char]::Boolean MoveNext()"):
        raise ValueError("Unexpected Upgrade loop branch")
    return dict(entry=code[:offset], counter=data["counter"].to_bytes(4, "little"),
                error=code[offset+148:offset+152], body=code[offset+120:offset+153])


def export(path, original, changed):
    table = inspect("upgrade-table", original)
    if inspect("upgrade-table", changed) != table:
        raise ValueError("The quota control changed the transition table")
    with (path / "UpgradeBytes.lean").open("w") as out:
        print("namespace UpgradeBytes", file=out)
        for field in ("code", "token"):
            print(f"def {field} : List Nat := {list(bytes.fromhex(table[field]))}", file=out)
        print(f"def cells : List Nat := {table['cells']}\nend UpgradeBytes", file=out)
    with (path / "QuotaBytes.lean").open("w") as out:
        for name, dll in (("Original", original), ("Reset", changed)):
            slices = block(inspect("upgrade-fields", dll))
            print("namespace", name, file=out)
            for key, value in slices.items():
                print(f"def {key} : List Nat := {list(value)}", file=out)
            print("end", name, file=out)
            print(name, "entry", slices["entry"].hex() or "empty", "charge", slices["body"].hex())


def check_reset(baseline, mutant):
    """Require the same split-field counterexample in both public roles."""
    name = "fields.empty.17.split width=1"
    for module, flag, message in (
        (handoff, "--handoff", "expected failed, got 101"),
        (server_handoff, "--server-handoff", "wrong HTTP handler count"),
    ):
        def label(case):
            return case.name if module is server_handoff else case[0]

        command = [*mutant, flag]
        previous = [case for case in module.schedules() if not label(case).startswith("fields.")]
        print(flag, "quota reset passed", module.check(command, previous), "earlier schedules.")
        rows = {label(case): case for case in module.field_cases()}
        row = rows[name]
        # A reset must still accept exactly 16 and reject 17 on one line.
        # Otherwise a changed limit could mimic the split-field failure.
        controls = [rows[f"fields.empty.{kind} width=1"]
                    for kind in ("16.single", "16.split", "17.single")]
        module.check([*baseline, flag], [*controls, row])
        module.check(command, controls)
        try:
            module.check(command, [row])
        except ValueError as error:
            if str(error) != f"{name}: {message}":
                raise
            print(flag, "rejected quota reset at", error)
        else:
            raise AssertionError("Missed per-line quota reset in " + flag)
