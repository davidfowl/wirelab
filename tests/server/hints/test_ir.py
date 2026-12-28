"""A matching load alone does not establish which Response field is read."""
import unittest

from .ir import check_setter


ENTRY = """
  br label %bb_0
bb_0:
  %gep_f_0 = getelementptr inbounds i8, ptr %arg_0, i64 224
  store i16 103, ptr %gep_f_0, align 2
  %gep_f_1 = getelementptr inbounds i8, ptr %arg_0, i64 226
  %bz8_2 = zext i1 true to i8
  store i8 %bz8_2, ptr %gep_f_1, align 1
"""


class SetterTests(unittest.TestCase):
    def test_exact_setter(self):
        check_setter(ENTRY)

    def test_different_field_or_value(self):
        for old, new in (("226", "130"), ("i1 true", "i1 false"), ("i16 103", "i16 100"),
                         ("%arg_0", "%arg_1"), ("ptr %gep_f_1", "ptr %gep_f_0")):
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, "setter"):
                check_setter(ENTRY.replace(old, new))

    def test_missing_or_ambiguous(self):
        for body in ("", ENTRY + ENTRY):
            with self.assertRaisesRegex(ValueError, "setter"):
                check_setter(body)
