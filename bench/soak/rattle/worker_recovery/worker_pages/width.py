"""Check each resumed read offer against the staged model after the last pause."""
from os import environ
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..report import require
from ..resident_entry import paused

HERE = Path(__file__).parent


def resume(row, digest, case, arm="handoff"):
    paused.check(row, arm, digest, case)
    kind, prefix_length = case
    if prefix_length < 16384 or kind == "small":
        return None
    # For both eligible cuts, exactly 32768 bytes precede the final marker.
    header, prefix, _, length = paused.request(*case)
    charge = paused.sizes.LIMIT if kind == "chunk" else length
    skip = len(header) + len(prefix) - prefix_length + 32768
    skip += len(paused.credit.FREE) * (2 if prefix_length == 16384 else 1)
    left = length - 32768
    widths, counts = [], []
    for offer, got in row["reads"]:
        if skip:
            skip -= got
            require(skip >= 0, "last marker")
        elif left:
            decoded = min(left, got)
            left -= decoded
            widths.append(offer)
            counts.append(decoded)
    require(not skip and not left, "incomplete tail")
    return charge, length, counts, widths


def check(projections):
    # The only generated terms are lists of measured natural numbers,
    # after paused.check validates the positive read fields and totals.
    script = ["import Cross"]
    expected = []
    for q, total, counts, offers in projections:
        require(len(counts) == len(offers) and counts and
                all(type(v) is int and v > 0 for v in (q, total, *counts, *offers)), "read values")
        script.append(f"#eval IO.println (Cross.resume {q} {total} {counts})")
        expected.append(offers)
    with TemporaryDirectory() as tmp:
        env = dict(environ, LEAN_PATH=tmp)
        lean = ["lean", "-DwarningAsError=true"]
        for src in (HERE.parent / "resident_entry" / "Park.lean", HERE / "Cross.lean"):
            subprocess.run([*lean, f"--root={src.parent}", "-o", Path(tmp) / f"{src.stem}.olean", src],
                           check=True, env=env, timeout=180)
        out = subprocess.check_output([*lean, "--stdin"], input="\n".join(script) + "\n",
                                      text=True, env=env, timeout=90)
    predicted = [list(map(int, line.split(","))) for line in out.splitlines()]
    require(len(expected) == len(predicted), "eligible cuts")
    return [actual == model for actual, model in zip(expected, predicted, strict=True)]
