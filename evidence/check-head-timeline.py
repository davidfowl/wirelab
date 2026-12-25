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
        if (len(CASES) != 12 or set(statuses) != CASES or failed != set(failures)
                or result.returncode != (101 if failures else 0)):
            raise AssertionError(result.stdout + result.stderr)
        print("Detected " + ", ".join(sorted(failed)) if failed else "12 fresh and reused read schedules and 6 readiness checks passed")


if __name__ == "__main__":
    run()
    run("lib.rs", "Some(slot) => head.first_byte(slot),",
        "Some(slot) => { let _ = head.first_byte(slot); Ok::<bool, io::Error>(true) },",
        ("eof_ends_session", "read_error_ends_session", "host_timeout_ends_session"))
    run("phase.rs", "self.read_error = None;", "",
        ("interrupted_read_preserves_syntax_rejection", "readiness_retries_preserve_budget"))
    run("phase.rs", "if !retry && error.kind() != io::ErrorKind::Interrupted {", "if !retry {",
        ("interrupted_read_retries", "repeated_interrupts_retry",
         "interrupted_read_preserves_syntax_rejection", "readiness_retries_preserve_budget"))
    run("phase.rs", "Ok(false) => continue,", "Ok(false) => break Ok(false),",
        ("readiness_retries_preserve_budget",))
    run("phase.rs", "self.read_error = Some(error.kind());\n                        break Err(error);",
        "break Err(error);", ("readiness_error_preserves_unread_bytes",))
    run("phase.rs", "left.min(PROMPT_NANOS)", "left",
        ("prompt_and_buffered_heads_skip_poll", "readiness_retries_preserve_budget"))
    run("phase.rs", "self.budget.limit > PROMPT_NANOS", "self.budget.limit >= PROMPT_NANOS",
        ("short_budgets_poll_before_read",))
    run("phase.rs", "self.probing && self.timed_out", "self.probing",
        ("setup_failure_does_not_enter_poll",))
    run("phase.rs", "self.probing && self.timed_out", "self.timed_out",
        ("only_the_capped_read_can_retry_would_block",))
    run("phase.rs", "self.timed_out = false;", "", ("readiness_retries_preserve_budget",))
