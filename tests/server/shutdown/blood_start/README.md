# Can a replacement serve the request that was already waiting?

Yes, in 24 Linux trials with the [startup deadline](../../../../spec/SHUTDOWN.md)
enabled. The supervisor kept its listener open. A client connected and
sent a GET before the first Blood process started. The failed process
gave up its copy of the listener. The replacement returned 200 and
`ok` on that same connection.

## Two points where Linux can refuse a thread

[The driver](threads.py) lets Blood size its task pool, then sets the
**child's** soft `RLIMIT_NPROC` to zero. Setting the limit before launch
would also change how the runtime sizes the pool. Each trial has a
control using the same binary and handshake with its limit unchanged.

| When the parent lowers the limit | Observed outcome with 1, 3 and 8 workers requested |
|---|---|
| Before the host forks the listener task | Invalid input in all 12 trials |
| After that fork, before the listener call | Startup expired in all 12 trials, at least 250 ms after the parent released the gate |
| Neither, at each of those same two points | All 24 controls served the waiting client and drained |

We ran the six pairs once, rebuilt and ran them three more times on
28 December 2026. Each run also detected the spare descriptor described
below. An earlier driver tried to read every descriptor at startup and
lost a race with an unrelated close. The driver now checks the inherited
descriptor by number at entry and scans all descriptors after join.

The driver requires a real `clone` or `clone3` for a thread to return
`EAGAIN` by the time it reads the failure report. It checks that the
failed host never entered accept and that the successful controls did.
After failure, readiness, preparation and draining must all report
false and the handler call count must be zero. The queue must still
contain the request at failure and after join.

The [host](host.blood) waits for an explicit exit command after join.
This lets the driver check that **no descriptor in the live process**
still points to the listening socket. Passing a spare copy into the
child deliberately breaks that check. Waiting for process exit before
looking would hide the mistake.

Blood can run a fork inline. The syscall record shows OS thread refusal.
It does not identify the task that needed the thread, establish a
recoverable Blood task error, or bound join time under a stalled runtime.
The [Vigil scenarios](../../../../spec/vigil/blood_start.vigil) cover the
startup decision and the queue with two workers and a guard. They
exclude OS thread creation and descriptor cleanup.

## Run the checks

Use Linux as a non-root user with procfs, permission to trace your own
child, strace with `--kill-on-exit` (tested on 6.13), Python 3 and
Blood 0.0.19. Run from the repository root with exclusive loopback
access if a private namespace is unavailable.

```sh
source env.sh
python -B -u -m tests.server.shutdown.blood_start.threads
python -B -u -m tests.server.shutdown.blood_start.check
vigil/bin/vigil check spec/vigil/blood_start.vigil
```

The [second driver](check.py) covers normal startup, invalid settings,
delayed task entry, stop, preparation and cancellation. Its altered
build publishes readiness without the guard. It checks a different
failure from Linux refusing a thread.
