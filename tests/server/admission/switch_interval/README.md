# Does the client thread switch interval explain long pauses?

[Issue 205](https://github.com/davidfowl/wirelab/issues/205) varies CPython’s
requested thread switch interval while keeping the instrumented .NET listener
fixed within each capture. Both intervals saw early EOFs on whole requests.
The shorter interval had fewer losses, but long pauses moved in both directions
across paired blocks. These runs do not establish a remedy.

## Run design

Each capture rebuilds the [listener and retirement probe](../receipt_order/)
and the [restore probe](../resume_delay/). Four blocks each contain all four
combinations once. Every combination occupies every launch position once.
The client ran on CPU 2 and the listener on CPU 4. The 100-tick idle policy
stayed unchanged.

Each of 128 incumbent connections sends an initial GET and up to 40 follow-ups.
Before follow-ups 2 through 40 the client requests 30 ms of sleep. In the
whole case (`observed`) each request goes out in one write. In the split case
(`pipelined`) the preceding write already carries the next request’s first
byte. A waiter joins 200 ms after worker submission.

CPython 3.12.14 applies the setting across the interpreter, including the
waiter and monitor. The runner checks it before and after each workload and
restores the prior value even on interruption. A temporary change between
samples would be invisible. The setting measures neither actual scheduling
frequency nor time waiting for a lock.

## Recorded results

Each row covers four launches and 20,992 planned incumbent requests. Pauses
are counted on the eligible follow-ups only. Waiter times are medians.

| Capture | Write | Interval ms | Verified | EOF | Unattempted | Pauses ≥100 ms | Waiter ms |
|---|---|---:|---:|---:|---:|---:|---:|
| First | Whole | 5 | 20,887 | 3 | 102 | 144 | 1,002 |
| First | Whole | 1 | 20,988 | 1 | 3 | 156 | 1,067 |
| First | Split | 5 | 20,992 | 0 | 0 | 311 | 1,205 |
| First | Split | 1 | 20,992 | 0 | 0 | 307 | 1,107 |
| Repeat | Whole | 5 | 20,741 | 20 | 231 | 270 | 1,112 |
| Repeat | Whole | 1 | 20,938 | 3 | 51 | 266 | 1,105 |
| Repeat | Split | 5 | 20,992 | 0 | 0 | 229 | 1,187 |
| Repeat | Split | 1 | 20,992 | 0 | 0 | 163 | 1,050 |

All 32 waiters received verified replies. In each capture 13 of 16 waited
at least a second. The separate idle test’s one-second limit does not grade
this busy workload.

Of the 27 EOFs, 25 followed retirement between verification of the prior
reply and the next send attempt. In repeat blocks 1 and 2 at 5 ms, clients
67 and 21 respectively began their send attempts before retirement and
returned from `sendall` after shutdown. Those markers leave delivery order
unresolved. The two busiest loss blocks alone account for 17 more failures
at 5 ms than at 1 ms. The observations within a launch share one listener.

The host also ran a compiler bootstrap. Replay of the first capture overlapped
the repeat. Compare within blocks and keep the two builds separate. The
measurements do not predict production throughput or describe other servers.

## Reproduce

From the repository root with the project environment loaded, run the
offline checks and replay each compact capture separately.

```bash
module=tests.server.admission.switch_interval
dir=tests/server/admission/switch_interval
python -B -m unittest "$module.test_run" "$module.test_report"
python -B -m "$module.report" "$dir/first.jsonl"
python -B -m "$module.report" "$dir/repeat.jsonl"
```

Replay checks the companion build metadata, schedule, placement, interval
readings and accounting. It runs the existing Lean checks for retirement
and restore crossings and prints per-block differences and resource medians.
Both saved captures intentionally exit 1 after the summary with
`Loss or incomplete pressure evidence retained`. Earlier errors require
investigation.

For a fresh Linux loopback capture, select two available CPUs and an output
directory outside the checkout. Keep the raw observations local.

```bash
out=$(mktemp -d)
python -B -m "$module.run" --keep "$out/raw" --cpus 2 4
python -B -m "$module.report" "$out/raw" --export "$out/sample"
```
