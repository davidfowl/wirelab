"""Run shared wire cases that use the C callback and TCP transport."""
import sys

from tests.library import cut_replies, duplex as d

d.APPS["c"] = ([sys.argv[1]], 0)
d.DIFFERENCES["reason"]["c"] = b"Internal Server Error"
d.DIFFERENCES["hint before refusal"]["c"] = d.HINT
for mode, cases in d.CASES.items():
    with d.host("c", mode) as port:
        for label, case, *arguments in cases:
            if case == d.outcomes or (case == d.incomplete and arguments[0] == b"/early"):
                continue
            case(port, "c", *arguments)
            print("c duplex", mode, "passed", label, flush=True)
        if mode == "normal":
            d.more_refusals(port, "c")
            print("c duplex passed 205, 304 and CONNECT refusals", flush=True)

for mode, grace in (("stop", True), ("expire", False)):
    with d.host("c", mode) as port:
        d.stopped(port, "c", grace)
    print("c duplex", mode, "passed shutdown and local write outcomes", flush=True)

cut_replies.run("c")
