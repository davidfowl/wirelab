"""Exercise idle read results with a real Rattle slot in a rustc test build."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/library/rattle/first_byte.rs"
SOURCE = ROOT / "src/rattle/src"
CASES = set(re.findall(r"#\[test\]\s+fn (\w+)", FIXTURE.read_text()))


def run(file=None, original=None, replacement=None, failures=()):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "src"
        shutil.copytree(SOURCE, work)
        shutil.copyfile(FIXTURE, work / "first_byte_tests.rs")
        with (work / "lib.rs").open("a") as root:
            root.write("\n#[cfg(test)] mod first_byte_tests;\n")
        if file:
            source = (work / file).read_text()
            if source.count(original) != 1:
                raise ValueError(f"expected one {original} in {file}")
            (work / file).write_text(source.replace(original, replacement))
        subprocess.run(["rustc", "--edition=2024", "--test", "-A", "dead_code",
                        "-A", "deprecated", "lib.rs", "-o", "checks"], cwd=work, check=True)
        result = subprocess.run(["./checks", "first_byte_tests::"], cwd=work,
                                capture_output=True, text=True, timeout=20)
        statuses = dict(re.findall(r"test first_byte_tests::(\w+) \.\.\. (ok|FAILED)", result.stdout))
        failed = {name for name, status in statuses.items() if status == "FAILED"}
        if (len(CASES) != 10 or set(statuses) != CASES or failed != set(failures)
                or result.returncode != (101 if failures else 0)):
            raise AssertionError(result.stdout + result.stderr)
        print("Detected " + ", ".join(sorted(failed)) if failed else "12 fresh and reused read schedules and 4 waiting checks passed")


if __name__ == "__main__":
    run()
    run("room.rs", "{ return self.phase.first_byte(slot); }",
        "{ let _ = self.phase.first_byte(slot); return Ok(true); }",
        ("eof_ends_session", "read_error_ends_session", "host_timeout_ends_session"))
    run("room.rs", "if error.kind() == io::ErrorKind::Interrupted {\n                self.read_error = None;",
        "if error.kind() == io::ErrorKind::Interrupted {",
        ("interrupted_read_preserves_syntax_rejection", "a_moved_wait_keeps_its_deadline"))
    run("room.rs", "if error.kind() == io::ErrorKind::Interrupted {\n                self.read_error = None;",
        "if false {\n                self.read_error = None;",
        ("interrupted_read_retries", "repeated_interrupts_retry",
         "interrupted_read_preserves_syntax_rejection", "a_moved_wait_keeps_its_deadline"))
    run("room.rs", "Some(earlier) => { *budget = earlier; true }", "Some(_) => true,",
        ("a_moved_wait_keeps_its_deadline",))
    run("room.rs", "if !self.reader.buffer().is_empty() { return Ok(true); }", "",
        ("prompt_and_buffered_heads_stay",))
    run("room.rs", "!resumed && (slot.alone() ||", "!resumed && (", ("parts_before_reading",))
    run("room.rs", "self.budget.limit <= PROMPT_NANOS", "self.budget.limit < PROMPT_NANOS",
        ("parts_before_reading",))
    run("room.rs", "if self.timed_out && !self.expired", "if !self.expired",
        ("setup_failure_does_not_part",))
    run("phase.rs", "left.min(self.patience)", "left",
        ("prompt_and_buffered_heads_stay", "a_moved_wait_keeps_its_deadline"))
