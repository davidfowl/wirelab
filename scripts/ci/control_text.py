"""Report controls whose source text moved since the last passing push.

A control edits a copy of a server or a model by its exact text and expects a test to
fail. When that text is rewritten, the control stops or edits code that no longer runs.
Running them all takes hours. This needs no build: for each script that replaces text,
take the strings it quotes that occurred once in a source file it names, and require
that they still occur once there. It looks at the scripts that verify.sh runs and at the
modules beside them in evidence/, also if another module makes their edits. Recorded experiments keep the text of their own revision.

It cannot see text put together while a script runs, or a control whose text stayed
while the rule moved somewhere else. Only running the control shows that."""
import ast
import os
from pathlib import PurePosixPath
import re
import subprocess
import sys

SCRIPTS = ("evidence", "tests", "tla", "verification")
SOURCES = ("src", "lean", "tla")
KINDS = {".cs", ".blood", ".rs", ".rt", ".lean", ".tla", ".c", ".h"}
# A shorter string, or a single word, says too little to be an edit.
SHORTEST = 10
# (script, text): why a text that no longer occurs once is right. The push stays red
# until the control is repaired or listed here.
ACCEPTED = {}


def git(*args, text=None):
    return subprocess.run(["git", *args], input=text, check=True, capture_output=True).stdout


def changed(base, head):
    paths = os.fsdecode(git("diff", "--no-renames", "--name-only", "-z", base, head, "--", *SOURCES)).split("\0")
    return [path for path in paths if PurePosixPath(path).suffix in KINDS]


def contents(revision, paths):
    """The text of each path, or nothing for one the revision does not have."""
    data = git("cat-file", "--batch", text="".join(f"{revision}:{path}\n" for path in paths).encode())
    found, at = {}, 0
    for path in paths:
        end = data.index(b"\n", at)
        header = data[at:end].split()
        at = end + 1
        if header[-1] == b"missing":
            found[path] = ""
            continue
        size = int(header[-1])
        found[path] = data[at:at + size].decode(errors="replace")
        at += size + 1
    return found


def quoted(script):
    """Each string in a script, except its docstrings."""
    tree = ast.parse(script)
    notes = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    return {node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in notes and len(node.value.strip()) >= SHORTEST
            and not re.fullmatch(r"\w+", node.value.strip())}


def names(script, path):
    """A script names a file by its name or its kind, as in "*.rs", or a model by its stem."""
    path = PurePosixPath(path)
    return path.name in script or path.parts[0] == "src" and f'"*{path.suffix}"' in script or re.search(rf"\b{re.escape(path.stem)}\b", script) is not None and path.suffix in (".lean", ".tla")


def runs(plan, path):
    """Whether verify.sh runs a script, or it is a module beside the checks."""
    return path in plan or re.search(rf"-m {re.escape(path[:-3].replace('/', '.'))}(?![\w.])", plan) is not None \
        or str(PurePosixPath(path).parent) == "evidence"


def moved(scripts, before, after):
    """(script, source, text, times it occurs now) for each quoted text that no longer occurs once."""
    found = []
    for name, script in sorted(scripts.items()):
        files = [path for path in before if names(script, path)] if re.search(r"\.replace\(|\baltered\(|\bbuilds\(", script) else []
        if not files:
            continue
        for text in sorted(quoted(script)):
            for path in files:
                if before[path].count(text) == 1 and (now := after[path].count(text)) != 1 \
                        and (name, text) not in ACCEPTED:
                    found.append((name, path, text, now))
    return found


def compare(base, head="HEAD"):
    sources = changed(base, head)
    if not sources:
        return []
    listed = os.fsdecode(git("ls-tree", "-r", "-z", "--name-only", head, "--", *SCRIPTS)).split("\0")
    plan = contents(head, ["verify.sh"])["verify.sh"]
    scripts = contents(head, [path for path in listed if path.endswith(".py") and runs(plan, path)])
    return moved(scripts, contents(base, sources), contents(head, sources))


if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("LAST_GREEN", "")
    if not base:
        sys.exit("Name the commit to compare with")
    found = compare(base)
    for name, path, text, now in found:
        print(f"{name} edits text that now occurs {now} times in {path}:\n    {text!r}")
    sys.exit(bool(found))
