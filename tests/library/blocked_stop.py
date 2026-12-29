"""Does the end of the C# grace period wait for a free thread?

Handlers block every thread of a pool that may not grow. Another request waits for its
content, or only for its cancellation. The server must cancel it when 500 ms have passed.
As a control the same clock is given as a host's own, whose timers need a pool thread.
Usage: python -m tests.library.blocked_stop"""
import os
import subprocess
import sys

COMMAND = ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll", "--blocked-stop"]
GRACE_MS, ALLOWANCE_MS = 500, 300


def stop(*mode):
    run = subprocess.run([*COMMAND, *mode], env=os.environ | {"DOTNET_PROCESSOR_COUNT": "2"},
                         capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr[-800:]
    return run.stdout.split()


def main():
    for kind in ("token", "upload"):
        for _ in range(3):
            word, *after = stop(kind, "system")
            assert word == "cancelled", f"{kind}: not cancelled while the pool was blocked"
            assert GRACE_MS <= float(after[0]) < GRACE_MS + ALLOWANCE_MS, f"{kind}: cancelled after {after[0]} ms"
        assert stop(kind, "host") == ["late"], f"{kind}: the control needed no pool thread"
        print(f"{kind}: cancelled on time in 3 stops, and late with a timer on the pool", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    main()
