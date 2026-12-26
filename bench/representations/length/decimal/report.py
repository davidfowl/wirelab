"""Check the complete rotations and report per-call medians and paired CPU changes."""
import csv
from pathlib import Path
from statistics import median
import sys

CASES = ["0", "3", "123", "4096", "65536", "16777216", "0003", "padded", "mix"]
MODES = ["OriginalString", "DecodeString"] + [
    name + form for name in ("Current", "Suffix", "Bounded", "Single", "Compact", "Guarded")
    for form in ("Char", "Byte")]
MIX_TOTAL = sum(int(CASES[i % 5]) for i in range(16384))


def read(path, reverse):
    with path.open() as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == len(MODES) * len(CASES)
    assert list(dict.fromkeys(r["mode"] for r in rows)) == (MODES[::-1] if reverse else MODES)
    samples = {}
    for row in rows:
        case, mode = row["case"], row["mode"]
        count = int(row["iterations"])
        assert count == (8192 if case == "padded" else 1 << 20)
        if case == "mix":
            expected = MIX_TOTAL * (count // 16384)
        else:
            expected = (3 if case == "padded" else int(case)) * count
        assert int(row["checksum"]) == expected
        for i in range(len(MODES)):
            assert float(row[f"process_ns_{i}"]) > 0 and float(row[f"elapsed_ns_{i}"]) > 0
        assert float(row["allocated_bytes"]) >= 0
        samples[case, mode] = row
    assert len(samples) == len(rows)
    return samples


def report(root):
    runs = [read(root / f"{direction}.csv", direction == "reverse") for direction in ("forward", "reverse")]

    def values(case, mode):
        return [float(run[case, mode][f"process_ns_{i}"]) for run in runs for i in range(len(MODES))]

    print("Process ns", *CASES)
    for mode in MODES:
        print(mode, *(f"{median(values(case, mode)):.2f}" for case in CASES))
        allocated = [median(float(run[case, mode]["allocated_bytes"]) for run in runs) for case in CASES]
        if any(allocated):
            print(mode, "B/call", *allocated)
    for mode in MODES:
        mix = values("mix", mode)
        print(mode, "mix by process", *(f"{median(part):.2f}" for part in (mix[:len(MODES)], mix[len(MODES):])))
    for mode in ("CompactByte", "CompactChar", "GuardedByte", "GuardedChar"):
        for case in CASES:
            pairs = list(zip(values(case, mode), values(case, "Current" + mode[-4:])))
            delta = median(100 * (x / y - 1) for x, y in pairs)
            print(mode, case, f"{delta:+.1f}% paired CPU, {sum(x < y for x, y in pairs)}/{len(pairs)} lower")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent)
