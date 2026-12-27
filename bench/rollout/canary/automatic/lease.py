"""One private nginx prefix, one monitor and one independent expiry process."""
from contextlib import contextmanager
import os
from pathlib import Path
import select
import subprocess
import sys
from tempfile import NamedTemporaryFile
import time


def owns(path, identity):
    try:
        return os.path.samestat(path.stat(), identity)
    except FileNotFoundError:
        return False


def disarm(staged, identity):
    # Withdraw the source of the hard link FIRST. If the monitor was
    # suspended just before link(), resuming it cannot undo expiry.
    if owns(staged, identity):
        staged.unlink(missing_ok=True)
    flag = staged.with_name("enabled")
    if owns(flag, identity):
        flag.unlink(missing_ok=True)


def guard(staged, until, fd):
    identity = os.fstat(fd)
    try:
        os.write(1, b"+")
        # Only the monitor owns the write end. Its exit causes EOF
        # even when finally cannot run.
        select.select([0], [], [], max(0, until - time.monotonic()))
    finally:
        disarm(staged, identity)


def publish(child, staged, flag, until):
    ready, _, _ = select.select([child.stdout], [], [], max(0, until - time.monotonic()))
    if not ready:
        return
    if child.stdout.read(1) != b"+":
        raise RuntimeError("expiry process failed to start")
    if time.monotonic() < until:
        try:
            os.link(staged, flag)
        except FileNotFoundError:
            if time.monotonic() < until:
                raise


@contextmanager
def lease(flag, until):
    with NamedTemporaryFile(dir=flag.parent, delete=False) as marker:
        staged = Path(marker.name)
        identity = os.fstat(marker.fileno())
        try:
            fd = marker.fileno()
            cmd = [sys.executable, "-B", __file__, str(staged), str(until), str(fd)]
            with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  pass_fds=(fd,), start_new_session=True) as child:
                try:
                    publish(child, staged, flag, until)

                    def active():
                        if child.poll() is not None and time.monotonic() < until:
                            raise RuntimeError("expiry process stopped early")
                        return owns(flag, identity)

                    yield active
                finally:
                    # Stop forwarding before waiting for the helper to exit.
                    disarm(staged, identity)
                    child.stdin.close()
                    try:
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        raise
        finally:
            if owns(staged, identity):
                staged.unlink(missing_ok=True)


if __name__ == "__main__":
    guard(Path(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3]))
