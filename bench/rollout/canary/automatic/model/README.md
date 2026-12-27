# Can a delayed monitor re-enable sampling?

[The guard](../lease.py) unlinks the staged name before it checks and
removes its own `enabled` link. [Lease.tla](Lease.tla) separates the
monitor's deadline check from the link operation. A monitor that passed
the check can stay paused through both cleanup steps, then try to link.

Run from the repository root with Java and the pinned TLC jar. The
runner creates the configuration and TLC state in a temporary directory.

```sh
TLC_JAR=/path/to/tla2tools.jar python -B -m bench.rollout.canary.automatic.model.check
```

TLC explored 23 distinct states. Once cleanup finishes, both names stay
absent. After deadline expiry or monitor death, weak fairness for the
guard's cleanup steps gives eventual withdrawal even if the monitor
never runs again. A link can still succeed **after expiry and before
revocation**. There is no wall-clock bound on the guard getting CPU.

Reversing cleanup must violate `Withdrawn`. TLC found this schedule.

1. The monitor checks the deadline, then pauses.
2. The deadline expires. The guard checks `enabled` and finds it absent.
3. The monitor resumes and creates the hard link.
4. The guard removes only the staged name and exits. Sampling stays on.

The model starts at helper readiness with one monitor, one guard, one
staging inode and one publication attempt. It assumes exclusive directory
ownership, atomic link and unlink, reliable pipe EOF and a surviving
guard. It omits parent cleanup, competing owners, filesystem errors and
nginx request handling. Expiry is an event. The model does not require
time to advance or verify the Python implementation.

[The executable regression](../test_lease.py) resumes a delayed publisher
immediately after the cleanup code inspects the switch. It attempts a
real hard link in a temporary directory. Reversing the two cleanup steps
in a disposable Python copy leaves the flag present and fails this test.
