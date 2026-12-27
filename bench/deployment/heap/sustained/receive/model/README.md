# Can the reader sleep past the next request?

Run from the repository root with the pinned TLC 2.19 jar. The script
uses a temporary directory and requires both controls to fail as expected.

```sh
bash bench/deployment/heap/sustained/receive/model/check.sh /path/to/tla2tools.jar
```

[Receive.tla](Receive.tla) models one warm socket after a complete
write, with no unread suffix. The [candidate](../direct.patch) enters
with an input lease and an optional hint. There is one reader, at most
one data arrival, one corresponding report and one optional stale
report. The reader may receive data before its report arrives.
Reports can coalesce.

The probe consumes the hint before trying the socket. It gets a buffer
only if needed. No hint or WouldBlock leads to release before arming.
The arm decision models the atomic check in
[Side.Wait](../../../../../../src/csharp/SocketWatch.cs). An earlier
report forces another probe. A later report wakes a sleeping reader.
TLC checks that the input is leased during receive and at handoff,
unleased when arming or asleep, and eventually read if data arrives.

* **drop** overwrites an early report while arming. After a probe sees
  no hint, the report arrives, then the reader sleeps with data queued.
  No second edge is required from the environment.
* **retain** leaves a warm lease held after a probe sees no hint. The
  first arm violates the return invariant.

Weak fairness applies to the reader and delivery of the data report.
No arrival is required. A positive-size receive succeeds when data is
queued and pool operations succeed. The model excludes other readers,
EOF, faults, cancellation, deadlines, scheduler delays and further
requests. It checks a bounded protocol, without verifying epoll or C#.
