"""Recompute box reuse from per-call observations, scoped to one method and process."""
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import re
import subprocess
import tempfile

from .run import HERE, ROUNDS, STAGES, WAVES, schedule


def recount(samples):
    previous = {}
    result = Counter()
    for box, caller, resumed, registered in samples:
        if (any(type(v) is not int for v in (box, caller, resumed, registered))
                or min(caller, resumed) < 1 or not 0 <= box <= len(previous)
                or registered not in (0, 1) or (not registered and caller != resumed)):
            raise ValueError("invalid box, thread or continuation")
        if box in previous:
            last_caller, last_consumer = previous[box]
            result["same" if last_caller == caller else "other"] += 1
            result["cross_consumer"] += last_consumer != caller
        previous[box] = caller, resumed
        result["migrated"] += caller != resumed
        result["registrations"] += registered
    result["distinct"] = len(previous)
    result["backed"] = len(samples)
    return result


def validate(row, key):
    repeat, lanes, split, pooled = key
    if (row["repeat"] != repeat or row["lanes"] != lanes or
            row["split"] is not split or row["pooled"] is not pooled or
            row["waves"] != WAVES or row["rounds"] != ROUNDS or
            row["connections"] != WAVES * lanes or row["replies"] != WAVES * lanes * ROUNDS):
        raise ValueError("unexpected schedule or incomplete connections")
    stages = {}
    for name, probe in zip(STAGES, row["probes"], strict=True):
        calls = probe["calls"]
        replies = row["replies"]
        if (probe["name"] != name or probe["completed"] != calls or type(calls) is not int or
                not (replies <= calls <= replies * 27 if name == "Fill" else calls == 3 * replies)):
            raise ValueError(f"incorrect {name} call count")
        data = recount(probe["samples"])
        for field in ("distinct", "same", "other", "registrations", "migrated"):
            if type(probe[field]) is not int or probe[field] != data[field]:
                raise ValueError(f"{name} {field} disagrees with trace")
        if data["backed"] > calls or (not pooled and data["distinct"] != data["backed"]):
            raise ValueError("impossible boxed calls or reuse in default builder")
        expected = "PoolingAsyncValueTaskMethodBuilder" if pooled else "AsyncTaskMethodBuilder"
        kind = probe["backingType"]
        if data["backed"]:
            if not kind.startswith("System.Runtime.CompilerServices." + expected + "`1+") or f"Wire+<{name}>" not in kind:
                raise ValueError("wrong method or builder")
        elif kind is not None:
            raise ValueError("unexpected backing type")
        data["calls"] = calls
        stages[name] = data
    fill, lines, heads = (stages[name] for name in STAGES)
    # A RequestLine can suspend at the initial Fill, LineBytes or both.
    # Split Fill registrations between initial and nested calls. A backed
    # ReadLineBytes needs at least one registration from the nested group.
    nested_calls = fill["calls"] - row["replies"]
    # One successful initial Fill supplies at least the first byte of the
    # 16-byte request line. Host and the empty line are shorter. A line
    # without a box cannot register any Fill, even if it reads inline.
    nested_max = min(nested_calls, 15 * lines["backed"])
    initial_min = max(heads["backed"] - lines["registrations"], fill["registrations"] - nested_max)
    initial_max = min(heads["backed"], row["replies"], fill["registrations"] - lines["backed"])
    if (nested_calls < lines["backed"] or heads["backed"] < lines["registrations"] or
            initial_min > initial_max):
        raise ValueError("inconsistent nested reads")
    return stages.items()


def prove(prefixes):
    code = (HERE / "Reuse.lean").read_text() + "\nopen Reuse\n"
    for samples in prefixes:
        stats = recount(samples)
        calls = ",".join(f"⟨{box},{caller},{resumed}⟩" for box, caller, resumed, _ in samples)
        ids = list(range(stats["distinct"]))
        code += (f"example : count [] [{calls}] = "
                 f"⟨{ids}, {stats['same']}, {stats['other']}⟩ := by decide\n")
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "Observed.lean"
        file.write_text(code)
        result = subprocess.run(["lean", file], text=True, capture_output=True, timeout=120)
        if result.returncode or "sorry" in result.stdout:
            raise ValueError(result.stdout + result.stderr)
        print(result.stdout, end="")


def replay(folder):
    info = json.loads((folder / "builds.json").read_text())
    hashes = info["builds"]
    for mode in ("default", "pooled"):
        for dll in ("Http11.dll", "Paired.dll"):
            if not re.fullmatch("[0-9a-f]{64}", hashes[mode][dll]):
                raise ValueError("missing build hash")
    if hashes["pooled"]["Http11.dll"] == hashes["default"]["Http11.dll"]:
        raise ValueError("control uses same library")
    counts = defaultdict(Counter)
    prefixes = []
    path = folder / "waves.jsonl.gz"
    with (gzip.open(path, "rt") if path.exists() else (folder / "waves.jsonl").open()) as rows:
        for line, key in zip(rows, schedule(), strict=True):
            row = json.loads(line)
            for stage, values in validate(row, key):
                counts[(*key[1:], stage)] += values
            if key[0] == 1:
                prefixes.extend(p["samples"][:12] for p in row["probes"] if p["samples"])
    prove(prefixes)
    print("lanes split pooled stage calls backed distinct same other registered migrated cross_consumer")
    for key, values in counts.items():
        print(*key, *(values[k] for k in ("calls", "backed", "distinct", "same", "other", "registrations", "migrated", "cross_consumer")))
