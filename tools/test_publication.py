"""Offline checks against disposable Git histories and synthetic labels."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

CHECKER = Path(__file__).with_name("publication.py").resolve()
HOOK = CHECKER.parents[1] / ".githooks/pre-push"
CANARY = "synthetic-8652"
LABELS = (" ".join(("PRIVATE", "DRAFT")), " ".join(("DO", "NOT", "PUBLISH")),
          "EMBAR" + "GOED", " ".join(("CONFIDENTIAL", "DISCLOSURE")))


class Publication(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # Never inherit a hook's index, work tree or Git configuration.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=str(self.repo), GIT_ALLOW_PROTOCOL="file",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "test@example.invalid")
        self.stage("README.md")
        self.base = self.commit()
        self.zero = "0" * len(self.base)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True,
                              text=True, capture_output=True).stdout.strip()

    def stage(self, name, text="ordinary notes"):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git("add", "--", name)
        return path

    def commit(self, message="update"):
        self.git("commit", "-qm", message, "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def update(self, tip, branch="main", old=None):
        ref = f"refs/heads/{branch}"
        return f"{ref} {tip} {ref} {old or self.zero}\n"

    def check(self, mode, data="", *, blocked=False):
        run = subprocess.run([sys.executable, "-B", CHECKER, mode], input=data, cwd=self.repo,
                             env=self.env, text=True, capture_output=True, timeout=15)
        self.redacted(run)
        self.assertEqual(run.returncode != 0, blocked, f"unexpected {mode} result")

    def redacted(self, run):
        output = (run.stdout + run.stderr).upper()
        self.assertFalse("TRACEBACK" in output, "checker crashed instead of refusing")
        self.assertFalse(any(part in output for part in (CANARY.upper(), *LABELS)),
                         "checker echoed a filename or restricted text")

    def test_sources(self):
        for path in (CHECKER, Path(__file__), HOOK):
            with self.subTest(source=path.name):
                self.check("text", path.read_text())

    def test_local_push(self):
        remote = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.git("init", "--bare", str(remote))
        for source in (HOOK, CHECKER):
            dest = self.repo / source.parent.name
            dest.mkdir()
            shutil.copy(source, dest)
        self.git("config", "core.hooksPath", ".githooks")
        self.git("push", str(remote), "main")
        self.stage(f"{CANARY}.txt", LABELS[0])
        self.commit()
        with self.assertRaises(subprocess.CalledProcessError) as failed:
            self.git("push", str(remote), "main")
        self.redacted(failed.exception)
        self.assertEqual(self.git("-C", str(remote), "rev-parse", "refs/heads/main"), self.base)

    def test_clean(self):
        self.check("text", "Progress report")
        self.stage("notes with spaces.txt")
        self.check("staged")
        self.check("push", self.update(self.commit(), old=self.base))
        self.check("history")

    def test_labels_in_stdin_and_staged_bytes(self):
        for i, label in enumerate(LABELS):
            with self.subTest(i=i):
                text = f"Title\n{label}: {CANARY}\n"
                self.check("text", text, blocked=True)
                name = f"notes/{CANARY}.data"
                self.stage(name, text).write_text("clean working copy")
                self.check("staged", blocked=True)
                self.stage(name).write_text(text)
                self.check("staged")

    def test_intermediate_paths(self):
        for prefix in ("", "docs/"):
            with self.subTest(prefix=prefix):
                branch = f"case{len(prefix)}"
                self.git("switch", "-qc", branch, self.base)
                path = self.stage(prefix + "private" + f"/{CANARY}.txt")
                self.check("staged", blocked=True)
                self.commit()
                path.unlink()
                self.git("add", "-u")
                tip = self.commit()
                self.check("push", self.update(tip, branch, self.base), blocked=True)

    def test_message_only_on_other_ref(self):
        self.git("switch", "-qc", "other")
        tip = self.commit(f"notes\n\n{LABELS[1]}: {CANARY}")
        self.git("switch", "-q", "main")
        self.check("push", self.update(self.base) + self.update(tip, "other"), blocked=True)
        self.check("history", blocked=True)

    def test_deleted_side_branch_content(self):
        self.git("switch", "-qc", "side")
        self.stage(f"{CANARY}.txt", LABELS[0])
        self.commit()
        self.git("switch", "-q", "main")
        # Keep the first parent's tree, with the label reachable only via the second.
        self.git("merge", "-q", "--no-ff", "-s", "ours", "-m", "merge", "side")
        self.git("branch", "-d", "side")
        tip = self.git("rev-parse", "HEAD")
        self.check("push", self.update(tip, old=self.base), blocked=True)
        self.check("history", blocked=True)

    def test_annotated_tag(self):
        self.git("tag", "-a", "v1", "-m", f"{LABELS[3]}: {CANARY}")
        tag = self.git("rev-parse", "refs/tags/v1")
        self.check("push", f"refs/tags/v1 {tag} refs/tags/v1 {self.zero}\n", blocked=True)
        self.check("history", blocked=True)

    def test_malformed_hook_input(self):
        line = self.update(self.base).strip()
        for invalid in (line.rsplit(" ", 1)[0], line + " extra", line.replace(self.zero, "abc")):
            self.check("push", invalid + "\n", blocked=True)

    def test_unknown_local_object_and_deletion(self):
        self.check("push", self.update("f" * len(self.base)), blocked=True)
        self.check("push", f"(delete) {self.zero} refs/heads/old {self.base}\n")


if __name__ == "__main__":
    unittest.main()
