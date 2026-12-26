"""Count Linux system calls during a separate, untimed interval on owned servers."""
from contextlib import contextmanager
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time


def parse_summary(text):
    """Parse strace -c -U calls,errors,name. Zero errors leave a blank column."""
    rows = [line.split() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("-")]
    if len(rows) < 3 or rows[0] != ["calls", "errors", "syscall"] or rows[-1][-1] != "total":
        raise ValueError("missing strace header, counts or total")
    counts = {}
    for row in rows[1:]:
        if len(row) == 2:
            row.insert(1, "0")
        calls, errors, name = row
        if name in counts or not re.fullmatch(r"[a-zA-Z0-9_]+", name):
            raise ValueError("unexpected system call name")
        calls, errors = int(calls), int(errors)
        if not 0 <= errors <= calls or not calls:
            raise ValueError("invalid system call counts")
        counts[name] = [calls, errors]
    total = counts.pop("total")
    if total != [sum(column) for column in zip(*counts.values())]:
        raise ValueError("strace totals disagree")
    return counts


def attached(pids, tracer):
    # -f follows new threads. Check all existing threads, including workers
    # that were forked before the tracer started and need their own -p.
    for pid in pids:
        tasks = list(Path(f"/proc/{pid}/task").iterdir())
        if not tasks:
            return False
        for task in tasks:
            try:
                status = (task / "status").read_text()
            except (FileNotFoundError, ProcessLookupError):
                return False
            if status.split("TracerPid:", 1)[1].split()[0] != str(tracer):
                return False
    return True


@contextmanager
def count_calls(pids):
    """Release the already warmed driver inside this block. Read counts after exit."""
    pids = tuple(pids)
    if not pids or len(set(pids)) != len(pids) or any(type(p) is not int or p <= 1 for p in pids):
        raise ValueError("expected distinct server process IDs")
    counts = {}
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "counts"
        cmd = ["strace", "-q", "-f", "-c", "-U", "calls,errors,name", "-S", "name", "-o", output]
        for pid in pids:
            cmd.extend(["-p", str(pid)])
        with subprocess.Popen(cmd, start_new_session=True) as tracer:
            try:
                deadline = time.monotonic() + 5
                while not attached(pids, tracer.pid):
                    if tracer.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("could not attach strace to all server threads")
                    time.sleep(.005)
                yield counts
                if tracer.poll() is not None:
                    raise RuntimeError("strace exited before the end of the measurement")
            finally:
                # Interrupt only the tracer. Its summary includes work between
                # attach and detach, so never mix this with untraced timings.
                tracer.send_signal(signal.SIGINT)
                try:
                    tracer.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    tracer.kill()
                    raise
        if tracer.returncode not in (0, -signal.SIGINT):
            raise RuntimeError("strace did not detach cleanly")
        counts.update(parse_summary(output.read_text()))
