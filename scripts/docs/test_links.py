"""Exercise the checker in a tiny repository, including edits outside Markdown."""
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from scripts.docs.links import check


class LinkTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.git("init", "-q")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self.git("add", name)

    def scan(self, *errors):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = check(self.root)
        self.assertEqual(status, int(bool(errors)), err.getvalue())
        self.assertEqual(err.getvalue().splitlines(), list(errors))
        return out.getvalue()

    def test_only_target_moves(self):
        self.write("README.md", "# Results\n\n[run](bench/report.json)")
        self.write("bench/report.json", "{}")
        self.scan()
        self.git("mv", "bench/report.json", "bench/new.json")
        # Even a local build leaving the old file behind must not mask the move.
        (self.root / "bench/report.json").write_text("{}")
        self.scan("README.md:3: missing path: bench/report.json")

    def test_headings(self):
        self.write("docs/README.md", "# **Using** `C#`?\n\n# Using C#\n\n<a id='old'></a>\n")
        self.write("index.md", "[first](docs/#using-c) [again](docs#using-c-1) [alias](docs/README.md#old)")
        self.scan()
        self.write("docs/README.md", "# Using C#\n\n<a id='old'></a>\n")
        self.scan("index.md:1: missing anchor in docs/README.md: docs#using-c-1")

    def test_markdown_syntax(self):
        self.write("pics/a b(1).png", "")
        self.write("guide/page.md", '''Café
====

[here](#caf%C3%A9) [file][ref] ![shot](/pics/a%20b(1).png?raw=1)

[ref]: ../pics/a%20b(1).png "title"

`[example](missing)` [web](https://example.org) <a href="//example.org">web</a>

```md
[example](missing)
```
''')
        self.assertIn("3 local links", self.scan())

    def test_missing_targets(self):
        self.write("docs/a.md", "# Hello\n[bad](#gone)\n![img](no.png)\n[escape](../../README.md)")
        self.scan("docs/a.md:2: missing anchor in docs/a.md: #gone",
                  "docs/a.md:3: missing path: no.png",
                  "docs/a.md:4: missing path: ../../README.md")

    def test_table_and_html(self):
        self.write("README.md", """| Photo | Guide |
| --- | --- |
| <img src="gone.png"> | [guide](missing.md) |

<!-- [ignore](missing.md) -->
""")
        self.scan("README.md:3: missing path: gone.png",
                  "README.md:3: missing path: missing.md")

    def test_line_ranges(self):
        self.write("file.cs", "first\nlast")
        self.write("a.md", "[range](file.cs#L1-L2) [here](#L1)")
        self.scan()
        self.write("file.cs", "first")
        self.scan("a.md:1: invalid line range: file.cs#L1-L2")

    def test_submodule_boundary(self):
        self.git("update-index", "--add", "--cacheinfo", "160000", "1" * 40, "sources/upstream")
        self.write("README.md", "[outside](sources/upstream/docs) [typo](sources/upstream2/docs)")
        self.scan("README.md:1: missing path: sources/upstream2/docs")
