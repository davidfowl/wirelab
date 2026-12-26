"""Match the two placements by probe identity, compiler output and CPU placement."""
import argparse
import json
from pathlib import Path

from .replay import HERE, PLACEMENTS, ordered, replay, require


def load(folder, name):
    return [json.loads(line) for line in (folder / f"{name}.jsonl").read_text().splitlines()]


def match(controls, native, reviews):
    # Single host. Control placements ran inline then joined. Both the
    # compiler trials and separate control repeat used reverse order.
    for p in PLACEMENTS:
        pin = controls[p][0]["binaries"]
        require(all(row["binaries"] == pin for rows in (controls, native, reviews)
                    for row in rows[p]), "probe identity")
        require(controls[p][0]["masks"] == reviews[p][0]["masks"] == native[p][0]["masks"],
                "different control CPUs")
    for key in ("checks", "library"):
        require(controls["inline"][0]["binaries"][key] != controls["joined"][0]["binaries"][key],
                "duplicate probe")
    require(native["inline"][-1]["outputs"] == native["joined"][-1]["outputs"], "compiler outputs")
    for a, b in zip(native["inline"][:-1], native["joined"][:-1], strict=True):
        require(a["phase"] == b["phase"] and a["masks"] == b["masks"], "unmatched stops")
    ordered(*(stamp for group, order in ((controls, PLACEMENTS), (native, PLACEMENTS[::-1]),
                                        (reviews, PLACEMENTS[::-1]))
              for p in order for row in (group[p][:-1] if group is native else group[p])
              for stamp in (row["begin"], row["end"])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE)
    root = parser.parse_args().folder
    controls, native, reviews = [{p: load(root, prefix + p) for p in PLACEMENTS}
                                 for prefix in ("", "native-", "review-")]
    match(controls, native, reviews)
    results = {}
    for p in PLACEMENTS:
        for series in (controls, reviews):
            replay(series[p], p, controls=True)
        results[p] = replay(native[p], p)
    print("Phase and client CPU. Microseconds, inline then joined.")
    print("callback to forward | task pair | listener | stop line | reader CPU | reader runnable")
    for row, a, b in zip(native["inline"][:-1], *results.values(), strict=True):
        print(row["phase"], row["masks"]["client"][0],
              *(round(values[i] / 1000, 2) for i in (3, 2, 4, 6, 7, 8) for values in (a, b)))
