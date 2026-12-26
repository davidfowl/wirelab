"""Replay socket evidence independently of the portable verdict or control label."""
import argparse
from collections import Counter
from io import BytesIO
import json
from pathlib import Path

from ..grace.replay import ORDER_ERROR, observe, report_order
from ..replay import BUDGET, EARLY, GRACE, LATE, MS, ordered, require, validate
from .capture import LIMIT, plan, shutdown

HERE = Path(__file__).parent
EMPTY_ERROR = "expected CRLF line, got b''"


def response(receipt):
    wire = receipt["wire"].encode("latin1")
    require(len(wire) <= LIMIT, "response exceeded capture bound")
    if receipt["end"] != "eof":
        return receipt["end"]
    if not wire:
        return "empty EOF"
    reader = BytesIO(wire)
    try:
        shutdown.reply(reader, {"status": 200, "length": 4, "data": "done",
                                "fields": {"connection": "close"}})
    except ValueError:
        return "incomplete or wrong reply"
    return "extra bytes" if reader.read(1) else "200 done EOF"


def check(row):
    """Certify only the three histories we observed. Leave other outcomes visible."""
    receipt = row["receipt"]
    result = response(receipt)
    error = row["verdict"].get("error")
    host = row["host"]
    if not host or error not in (None, ORDER_ERROR, EMPTY_ERROR):
        return "unclassified", result, error
    a, b, c = host["readers"]
    x, y, z = row["peers"]
    names, stamps = zip(*row["reports"])
    require(host["frequency"] == 1000 * MS and not host["delay_ms"]
            and [r["id"] for r in (a, b, c)] == [1, 2, 3], "clock or identity")
    require(b["mode"] == row["mode"] and row["hold"] == "none", "wrong control")
    require(all(r["due"] - r["start"] == BUDGET for r in (a, b, c)), "body budget")
    require(row["stop"] < row["earliest"] - EARLY
            and row["latest"] + LATE < row["stop"] + GRACE - EARLY
            and row["draining"] + GRACE + LATE < row["younger"], "deadline overlap")
    grace = host["callback"]
    ordered(*stamps)
    ordered(row["stop"], host["arm"], host["armed"], stamps[4], row["draining"])
    ordered(host["armed"], grace, c["observed"], c["printing"])
    ordered(row["stop"] + GRACE - EARLY, grace)
    require(names[:6] == ("ready", "reading", "reading", "reading", "draining", "failed")
            and a["result"] == c["result"] == "failed", "wrong reader reports")
    ordered(a["printing"], stamps[5], x["checking"], x["eof"], x["returning"])
    require(stamps[5] < min(b["printing"], c["printing"]), "ambiguous first failure")
    ordered(row["earliest"] - EARLY, x["returning"], row["latest"] + LATE)
    ordered(x["returning"], *y["sends"][1])
    ordered(y["sends"][1][0], b["inputDone"], b["observed"], b["printing"], b["printed"])
    if b["inputDone"] >= min(grace, row["stop"] + GRACE):
        return "early input completion unconfirmed", result, error
    require(b["result"] == "complete 1" and a["outcome"] == "BodyTimeout"
            and c["outcome"] == "Cancelled", "wrong host outcome")
    if not error:
        observe(row)
        validate(row)
        require(result == "200 done EOF" and "diagnostic" not in receipt, "portable success")
        ordered(y["checking"], receipt["checking"], receipt["first"], receipt["last"],
                receipt["ended"], y["eof"])
        ordered(b["printed"], b["writeStart"], b["writeDone"], b["settled"])
        ordered(b["writeStart"], receipt["first"])
        if b["mode"] != "none":
            return "control did not cause failure", result, None
        require(not b["holdStart"] and not b["holdEnd"], "unexpected hold")
        return "pass", result, None

    require("restart" not in row["verdict"] and "eof" not in y
            and len(z["sends"]) == 1 and "eof" not in z, "continued after failure")
    if b["mode"] == "none" or not b["holdStart"] or result != "empty EOF":
        return "unclassified", result, error
    require(b["outcome"] == "Cancelled" and not b["writeDone"], "wrong cancellation outcome")
    require("first" not in receipt and "last" not in receipt, "bytes at empty EOF")
    if not b["holdStart"] <= grace <= b["holdEnd"]:
        return "hold missed callback", result, error
    if error == ORDER_ERROR:
        report_order(row)
        require(b["mode"] == "input" and not b["writeStart"] and "checking" not in receipt,
                "unexpected write or read")
        ordered(b["inputDone"], b["holdStart"], b["holdEnd"], b["observed"])
        ordered(grace, b["settled"], b["observed"])
        ordered(stamps[-1], receipt["diagnostic"], receipt["ended"])
        return "cancelled before handler returned", result, error

    require(b["mode"] == "write" and names[6:] == ("complete 1", "failed", "stopped TimedOut 0"),
            "wrong report order")
    ordered(b["printed"], b["holdStart"], b["holdEnd"], b["writeStart"], b["settled"])
    ordered(b["printing"], stamps[6], y["checking"], receipt["checking"],
            receipt["ended"], row["rejected"], stamps[7])
    ordered(c["printing"], stamps[7])
    require("diagnostic" not in receipt, "EOF already observed")
    return "write entered after grace", result, error


def read(path):
    rows = list(map(json.loads, path.read_text().splitlines()))
    require([(r["block"], r["busy"], r["mode"]) for r in rows] == list(plan()), "schedule")
    require(all(r["binaries"] == rows[0]["binaries"] and r["cpu"] == rows[0]["cpu"]
                and (r["cpu"] == r["server"]) == r["busy"] for r in rows), "build or placement")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=HERE / "trials.jsonl")
    for key, count in Counter((r["mode"], *check(r)) for r in read(parser.parse_args().path)).items():
        print(count, *key)
