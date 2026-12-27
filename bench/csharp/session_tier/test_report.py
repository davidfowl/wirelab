import json
import unittest

from .build import METHOD, early
from .control import HERE, validate
from .report import load, layouts, timing


class SessionTier(unittest.TestCase):
    def setUp(self):
        self.rows = load()
        self.ids = self.rows[0]["ids"]
        self.stock, self.early = map(json.loads, (HERE / "control.jsonl").read_text().splitlines())

    def test_repeat(self):
        repeat = load(name="reserved.jsonl")
        first = {w["server"]["cpu_ns"] for row in self.rows for w in row["windows"]}
        self.assertFalse(any(w["server"]["cpu_ns"] in first for row in repeat for w in row["windows"]))

    def test_unique_source(self):
        for source in ("", METHOD + METHOD):
            with self.assertRaises(ValueError):
                early(source)

    def test_later_tier_is_insufficient(self):
        self.early["stores"][1]["listings"][:0] = self.stock["stores"][1]["listings"]
        with self.assertRaisesRegex(ValueError, "first Session tier"):
            validate(self.early, "early", self.ids)

    def test_unchanged_stock_full(self):
        self.stock["stores"][0] = self.early["stores"][0]
        with self.assertRaisesRegex(ValueError, "first Session tier"):
            validate(self.stock, "stock", self.ids)

    def test_missing_size(self):
        self.early["stores"].pop()
        with self.assertRaises(ValueError):
            validate(self.early, "early", self.ids)

    def test_wrong_method(self):
        h = self.early["stores"][0]["listings"]
        h[0] = h[0].replace("Wire:Session(", "Wire:Fill(")
        with self.assertRaisesRegex(ValueError, "Session listing"):
            validate(self.early, "early", self.ids)

    def test_hold_stalled(self):
        self.early["dispatch"][0].update(complete=7, pending=1)
        with self.assertRaisesRegex(ValueError, "callback"):
            validate(self.early, "early", self.ids)

    def test_library_layout_mismatch(self):
        rows = list(map(json.loads, (HERE / "layout.jsonl").read_text().splitlines()))
        rows[0]["library"] = rows[1]["library"]
        with self.assertRaisesRegex(ValueError, "layout identity"):
            layouts(rows, self.ids)

    def test_host_mismatch(self):
        self.stock["ids"]["Store.dll"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "identity"):
            validate(self.stock, "stock", self.ids)

    def test_clock_balance(self):
        self.rows[0]["windows"][0]["client"]["residual_ns"] += 1
        with self.assertRaisesRegex(ValueError, "client"):
            timing.validate(self.rows)

    def test_later_listing_not_required(self):
        for case in self.stock["stores"]:
            del case["listings"][1:]
        validate(self.stock, "stock", self.ids)


class Layout(unittest.TestCase):
    def setUp(self):
        from .layout import AWAIT, check

        self.check = check
        symbols = (2 * ["Wire::System.Threading.Tasks.ValueTask Fill()"] +
                   3 * ["Wire::T RequestLine(Boolean)"] + 11 * [AWAIT + "Void Await(...)"])
        name = dict(owner="Wire", name="Session", token=10)
        self.data = dict(layout="runtime", module="synthetic", declaration=dict(name, flags=8192),
                         body=dict(name, bytes="2a", rows=[dict(symbol=s) for s in symbols]))

    def test_machine(self):
        self.data["layout"] = "state-machine"
        with self.assertRaisesRegex(ValueError, "runtime async"):
            self.check(self.data, "stock")

    def test_different_method(self):
        self.data["body"]["token"] = 11
        with self.assertRaisesRegex(ValueError, "Session body"):
            self.check(self.data, "stock")

    def test_empty_stub(self):
        self.data["body"]["rows"].clear()
        with self.assertRaisesRegex(ValueError, "request loop"):
            self.check(self.data, "stock")

    def test_symbols_do_not_establish_semantics(self):
        self.data["body"]["rows"].reverse()
        self.assertEqual(self.check(self.data, "stock")["bytes"], 1)
