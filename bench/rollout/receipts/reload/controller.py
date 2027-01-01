"""One nginx reload from a disposable primary with no acknowledgement."""
from contextlib import ExitStack, suppress
import fcntl
import os
from pathlib import Path
import select
import signal
import stat
import sys
from tempfile import NamedTemporaryFile

from ..replay import require


def writers(fds):
    pipes = []
    poll = select.poll()
    for fd in fds:
        info = os.fstat(fd)
        require(stat.S_ISFIFO(info.st_mode) and fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_WRONLY,
                "expected an origin stdin writer")
        pipes.append(info.st_ino)
        poll.register(fd, 0)  # A pipe with no reader reports POLLERR even without POLLOUT.
    require(len(pipes) == len(set(pipes)) == 2 and not poll.poll(0), "missing or closed origin pipe")
    return pipes


def primary(config, staged, master_fd, old, new):
    print(*writers((old, new)), flush=True)
    require(sys.stdin.buffer.readline() == b"reload\n", "missing reload request")
    os.replace(staged, config)
    signal.pidfd_send_signal(master_fd, signal.SIGHUP)
    os.kill(os.getpid(), signal.SIGKILL)


async def interrupt(master, config, replacement, hosts, now, step):
    """Retain both origin writers in the standby. The caller owns the deadline."""
    import asyncio

    def live():
        require(master.poll() is None and all(host.poll() is None for host in hosts),
                "master or origin exited during reload")
        return tuple(host.stdin.fileno() for host in hosts)

    fds = live()
    expected = writers(fds)
    with ExitStack() as stack:
        master_fd = os.pidfd_open(master.pid)
        stack.callback(os.close, master_fd)
        with NamedTemporaryFile("w", dir=config.parent, delete=False) as staged:
            stack.callback(Path(staged.name).unlink, missing_ok=True)
            staged.write(replacement)
        # Run a fresh interpreter. The paced driver may already have threads.
        child = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", __name__, config, staged.name, str(master_fd), *map(str, fds),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, pass_fds=(master_fd, *fds))
        try:
            step["primary_pid"] = child.pid
            line = await child.stdout.readline()
            require(line == f"{expected[0]} {expected[1]}\n".encode() and writers(live()) == expected,
                    "primary did not inherit both origin writers")
            step.update(writers=expected, reload=now())
            child.stdin.write(b"reload\n")
            await child.stdin.drain()
            code = await child.wait()
            step["controller_exit"] = code
            require(code == -signal.SIGKILL, "unexpected primary exit")
            step.update(lost=now(), retained=writers(live()))
            require(step["retained"] == expected, "standby lost an origin writer")
            require(await child.stdout.read(1) == b"", "unexpected primary acknowledgement")
            step["channel_eof"] = True
        finally:
            child.stdin.close()
            if child.returncode is None:
                with suppress(ProcessLookupError):
                    child.kill()
                await child.wait()


if __name__ == "__main__":
    primary(*sys.argv[1:3], *map(int, sys.argv[3:]))
