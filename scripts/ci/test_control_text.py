import unittest

from scripts.ci.control_text import moved, names, quoted, runs

CONTROL = '''"""Edits if (old rule) in Server.cs."""
text = text.replace("if (old rule)", "if (true)")
'''


class ControlText(unittest.TestCase):
    def check(self, before, after, script=CONTROL, path="src/csharp/Server.cs"):
        return moved({"evidence/check.py": script}, {path: before}, {path: after})

    def test_text_that_stays(self):
        self.assertEqual(self.check("a if (old rule) b", "c if (old rule) d"), [])

    def test_text_that_moved(self):
        self.assertEqual(self.check("if (old rule)", "if (new rule)"),
                         [("evidence/check.py", "src/csharp/Server.cs", "if (old rule)", 0)])

    def test_text_that_now_occurs_twice(self):
        self.assertEqual(self.check("if (old rule)", "if (old rule) if (old rule)")[0][3], 2)

    def test_a_deleted_file(self):
        self.assertEqual(self.check("if (old rule)", "")[0][3], 0)

    def test_a_repaired_control(self):
        self.assertEqual(self.check("if (old rule)", "if (new rule)", CONTROL.replace("old", "new")), [])

    def test_a_file_the_script_does_not_name(self):
        self.assertEqual(self.check("if (old rule)", "", path="src/csharp/Wire.cs"), [])

    def test_a_script_that_edits_nothing(self):
        self.assertEqual(self.check("if (old rule)", "", CONTROL.replace(".replace(", ".check(")), [])

    def test_a_script_whose_edits_another_module_makes(self):
        script = CONTROL.replace("text = text.replace(", "broken = pools.altered(\"csharp\", ")
        self.assertEqual(self.check("if (old rule)", "", script)[0][3], 0)

    def test_a_script_whose_edits_altered_builds_makes(self):
        script = CONTROL.replace("text = text.replace(", "edits = builds(\"csharp\", ")
        self.assertEqual(self.check("if (old rule)", "", script)[0][3], 0)

    def test_a_script_that_names_a_kind_of_file(self):
        script = 'alter(folder.glob("*.blood"), text.replace("if old && rule", ""))'
        self.assertEqual(self.check("if old && rule", "", script, "src/blood/file.blood")[0][3], 0)
        self.assertFalse(names(script, "src/csharp/Server.cs"))

    def test_docstrings_and_single_words_are_not_edits(self):
        self.assertEqual(quoted('"""A note about it."""\nx = "transferred"\ny = "a = b + c;"\n'), {"a = b + c;"})

    def test_a_model_is_named_by_its_stem(self):
        self.assertTrue(names('check("Ingress", [])', "lean/Ingress.lean"))
        self.assertFalse(names('"Server"', "src/csharp/Server.cs"))

    def test_only_what_verify_runs(self):
        plan = "python -u tests/a/listener.py\npython -m tests.a.model --x\n"
        for path, expected in (("tests/a/listener.py", True), ("tests/a/model.py", True), ("tests/a/mod.py", False),
                               ("evidence/altered.py", True), ("evidence/old/run.py", False)):
            self.assertEqual(runs(plan, path), expected, path)


if __name__ == "__main__":
    unittest.main()
