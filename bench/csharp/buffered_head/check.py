"""Keep the original rejection and check each measured library separately."""
from pathlib import Path
import re
import sys

from bench.csharp.jit_quiet.report import load, require

HERE = Path(__file__).parent
MODES = ("inline", "first", "field", "both")


def amounts(row, failed=False):
    expected = MODES[:2] if failed else MODES
    require((row["status"] != 0) == failed and
            (row["error"].endswith("Unexpected response") if failed else row["error"] == ""), "outcome")
    result = []
    for i, (item, mode) in enumerate(zip(row["rows"], expected, strict=True)):
        require(item["mode"] == mode and item["reads"] == "16384" and item["connections"] == "128"
                and item["requests"] == item["replies"] == "8192", "split counts")
        require(item["registrations"] == item["suspensions"] == str(i.bit_count() * 8192), "suspensions")
        result.append(int(item["allocated_bytes"]))
    require(min(result) > 0, "allocation")
    return result


def check(folder=HERE):
    stock, shortcut, dropped = load(folder / "controls.jsonl")
    direct, = load(folder / "direct.jsonl")
    manifest = [line.split() for line in (folder / "builds.txt").read_text().splitlines()]
    for arm, row, entry in zip(("stock", "early", "dropped", "direct"),
                               (stock, shortcut, dropped, direct), manifest, strict=True):
        name, source, library, probe = entry
        require(name == arm and re.fullmatch("[0-9a-f]{64}", source) and
                row["arm"] == ("early" if arm == "direct" else arm) and
                row["check"] == probe == stock["check"] and library == row["library"], "identity")
    require(len({r["library"] for r in (stock, shortcut, dropped, direct)}) == 4, "same binary")
    amounts(dropped, True)
    base, original, candidate = map(amounts, (stock, shortcut, direct))
    require(original[2] > base[2] and original[3] > base[3], "missing suspension regression")
    for name, values in zip(("stock", "shortcut", "direct"), (base, original, candidate)):
        print(name, [round(n / 8192, 3) for n in values])
    require(all(a <= b for a, b in zip(candidate, base)), "allocation increased")
    return stock, direct


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
