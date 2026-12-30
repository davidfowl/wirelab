"""Translate a shared-budget capture into two ordered Vigil observations."""
import argparse
import json
from pathlib import Path

from .run import check


def render(data):
    # Validate event order, multiplicity and types before grouping neighbouring
    # observations. Each mark carries measured values, never the expected ones.
    name = data["adapter"]
    check(data, name)
    lines = [f'-- {name} adapter SHA-256 {data["sha256"]}']
    if name == ".NET 11":
        lines.append(f'-- Http11.dll SHA-256 {data["library_sha256"]}')
    for scenario, row in enumerate(data["runs"], 1):
        def mark(tick, label, *keys):
            values = ",".join(str(int(events[key])) for key in keys)
            lines.append(f"  {label}({values}) {tick}")

        events = dict(row["events"])
        lines.extend(("", f'trace "{name} refund {row["stopped"]} of four"',
                      f"  from scenario {scenario} seed 0",
                      "  observes survivor, occupied, stopped, fixed_three, chunked, "
                      "fixed_two, refused, granted, finished, recovered",
                      "  expect holds"))
        mark(1, "survivor", "survivor grant", "survivor alone")
        mark(2, "occupied", "stopping grant", "both held")
        mark(3, "stopped", "after stop", "stopped EOF")
        mark(4, "fixed_three", "fixed three")
        mark(5, "chunked", "chunked")
        if "fixed two" in events:
            mark(6, "fixed_two", "fixed two")
        mark(7, "refused", "after refusals")
        mark(8, "granted", "contender grant", "full again")
        mark(9, "finished", "contender reply", "after contender EOF")
        mark(10, "recovered", "survivor reply", "after survivor EOF")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    print(render(json.loads(parser.parse_args().capture.read_bytes())), end="")
