"""Exercise the Blood duplex producer observer without a compiler or socket."""
import re
from unittest import TestCase

from . import proof

SYMBOL = "a" * 32
BODY = ("  %slot_36 = alloca i8, align 1\n"
        + proof.TERMINAL.replace("$HASH", "$" + SYMBOL).replace("Live_INSTANCE", "Live_123")
        + "\nbb_26:\n  %r_64 = call fastcc i8 @blood$wire_wire.failure_ab$" + SYMBOL
        + "(ptr %arg_7)\n  br label %bb_29\nbb_27:\n  br label %bb_17\n")


class Terminal(TestCase):
    def test_consistent_renumbering(self):
        proof.check_branch(BODY, SYMBOL)
        renamed = re.sub(r"\b(r_|bz8_|slot_|gep_f_|bb_)(\d+)\b",
                         lambda m: m[1] + str(int(m[2]) + 100), BODY)
        proof.check_branch(renamed, SYMBOL)

    def test_reject_rewired_decision(self):
        for original, changed in (
            ("i1 %r_40, i1 %r_41", "i1 %r_40, i1 %r_40"),
            ("zext i1 %r_42", "zext i1 %r_41"),
            ("%r_52.b8 = load i8, ptr %slot_36", "%r_52.b8 = load i8, ptr %slot_35"),
            ("(ptr %arg_6)", "(ptr %arg_5)"),
            ("icmp eq i64 %r_45, 0", "icmp ne i64 %r_45, 0"),
            ("ptr %arg_7, i64 10", "ptr %arg_7, i64 9"),
            ("xor i1 %r_52, true", "xor i1 %r_52, false"),
            ("label %bb_19, label %bb_20", "label %bb_20, label %bb_19"),
            ("br i1 %r_54,", "br i1 %r_52,"),
            ("label %bb_21, label %bb_22", "label %bb_22, label %bb_21"),
            ("icmp uge i64", "icmp ugt i64"),
            ("label %bb_26, label %bb_27", "label %bb_27, label %bb_26"),
            ("label %bb_26, label %bb_27", "label %bb_26, label %bb_26"),
            ("wire_wire.failure_ab", "wire_wire.unrelated_ab"),
        ):
            with self.subTest(original=original):
                self.assertEqual(BODY.count(original), 1)
                with self.assertRaises(ValueError):
                    proof.check_branch(BODY.replace(original, changed), SYMBOL)

    def test_reject_outside_use_or_entry(self):
        for instruction in ("store i8 1, ptr %slot_36, align 1", "br label %bb_20"):
            with self.subTest(instruction=instruction), self.assertRaises(ValueError):
                proof.check_branch(BODY + f"bb_30:\n  {instruction}\n", SYMBOL)
