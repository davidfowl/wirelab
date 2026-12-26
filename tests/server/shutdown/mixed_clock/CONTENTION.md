# Can too much build load alone fail the mixed stop?

**Yes.** On two CPUs shared with 16 or more looping compilers, the .NET
schedule failed in 118 of 200 stops at the original limits. We found no
stop where the server ended a response before its grace. The
[original failure](https://github.com/davidfowl/wirelab/issues/235) was at
writer 2. Ours were all at writer 3 or later, so its cause is still open.

| CPUs | Builds | Stops | Passed | Too late | Cut off | Report order |
|---:|---:|---:|---:|---:|---:|---:|
| 4 | 0–8 | 45 | 45 | 0 | 0 | 0 |
| 4 | 16 | 15 | 14 | 1 | 0 | 0 |
| 2 | 8 | 40 | 39 | 1 | 0 | 0 |
| 2 | 12 | 40 | 37 | 3 | 0 | 0 |
| 2 | 14 | 120 | 92 | 18 | 10 | 0 |
| 2 | 16 | 40 | 23 | 4 | 12 | 1 |
| 2 | 18 | 120 | 58 | 39 | 21 | 2 |
| 2 | 22 | 40 | 1 | 11 | 28 | 0 |

- **Too late:** both bodies and reports arrived, but after 1,000 ms.
- **Cut off:** reader 3 got part of its body. EOF came at 1,210.9 ms or later
  in all 71. In 40 the client only resumed reading after 1,000 ms.
- **Report order:** reader 3 got all 16 MiB, then saw `interrupted 1` where
  the driver expected `written 3`. The success report came next.

## What happened before the wrong report?

Two of the three report-order failures kept the server's clocks. Times are
in milliseconds from sending stop.

| Run | Timer armed | Writer 3 returned | Cancellation callback | 1 reported | 3 reported | Client EOF |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 172.6 | 1,149.8 | 1,174.5 | 1,179.9 | 1,197.9 | 1,276.6 |
| 2 | 256.0 | 1,250.3 | 1,259.6 | 1,260.7 | 1,317.6 | 1,435.8 |

Writer 3 succeeded inside the server's own grace, less than 25 ms before the
callback. Its report then waited for a CPU while cancellation released
writer 1. The two sides also start counting at different times. The client
counts from sending stop. The server counts from arming its timer, here
173–256 ms later.

`--control` holds report 3 until 1 has printed, without load or sleeping.
It gave the same first status and the same later reports in 6 of 6 runs.

## Is the timer early?

By less than one kernel tick. The callback ran 997.1 ms or more after arming.
`CancelAfter` counts a coarse clock, which has a 4 ms resolution on this
host. The [audit](contended.py) allows one tick and rejects anything earlier.

## What should a failed run mean?

It stays a failure. The limits and the portable suite are unchanged. A
qualification run needs CPUs that are not shared with builds. Rerunning
until it passes would hide a real early cutoff. Use the recorded EOF and
reports to tell them apart. **An EOF before 1,000 ms is not explained by
this experiment.**

## Repeat

```sh
source env.sh
python -B -m tests.server.shutdown.mixed_clock.contended
export DOTNET_PROCESSOR_COUNT=2
python -B -m tests.server.shutdown.mixed_clock.contended --control 6
python -B -m tests.server.shutdown.mixed_clock.contended --seconds 60 --builds 14,18 --cpus 0,1
```

The first line checks the [460 archived stops](contended.jsonl). The last
collects new ones on Linux with .NET, Blood and rustc available. Builds run
in temporary directories. Half compile the Blood checks and half compile
the Rust library that Rattle uses. Each group of five stops shares one set
of builds, so its trials are correlated.

The archive used the [traced copy](probe.py) at 1e28383 with SDK 11.0.101 on
Linux 6.18.58.1 x86-64 under WSL 2, with 20 CPUs visible. Some two-CPU runs
were collected side by side on separate pairs. A native Rattle bootstrap
also ran on the host throughout. Failures marked too late or cut off have
client observations but no server clocks. Before this change the capture
also dropped the clocks for a mismatch at writer 3.
