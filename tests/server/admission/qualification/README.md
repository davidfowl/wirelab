# Does every incumbent finish, and what stays charged?

[C# progress after announced reconnects](REUSE.md) · [#341](https://github.com/davidfowl/wirelab/issues/341)

[#244](https://github.com/davidfowl/wirelab/issues/244) checks two parts of the
[connection policy](../../../../spec/CONNECTIONS.md) on Linux. These are
experimental acceptance criteria for the example and test hosts. They cannot
qualify an unspecified deployment.

## Criteria set before capture

* Run the existing whole-GET busy workload with every slot occupied.
  Require all 41 replies per incumbent and the extra waiter's verified
  reply. Keep the 30 ms requested pause, 200 ms waiter delay and 100 ms
  idle floor. Report late client sends separately. An EOF still fails,
  even after a legitimate retirement. A silent peer's one-second
  replacement rule is a different check.
* Give two listeners A/B and serial hosts C/D the same eight-byte
  request budget. Hold two bytes on each. Put one three-byte request
  in each host's accept queue. Stop A, abort C, complete D, then
  complete both successors and B. Require stable free balances
  0, 2, 1, 0, 3, 6, 8. No queued request can receive a grant while
  its host is occupied. An over-budget request must get a final 503
  before 100 Continue. Check a fresh grant after recovery.
* Set a hard 512-descriptor ceiling on each multi-host child. For this
  small fixture require peak resident memory below or equal to 128 MiB
  on .NET and 48 MiB on Blood and Rattle. After cleanup no additional
  socket may remain relative to the startup count minus A. Measure
  the kernel queues separately from accepted sockets. No inference of
  a global backlog cap follows from offering one waiter per host.

## Reproduction

Dispatch [Busy clients and shared limits](https://github.com/davidfowl/wirelab/actions/workflows/server-qualification.yml)
on main. One standard Linux job has a five-minute ceiling. It reuses the
fast checks' compiler archives. No push trigger, nightly work or native
Rattle compiler bootstrap. Each server runs by itself on the runner.
A failed launch stays red and the remaining measurements still run.
Download the run's qualification artifact within 14 days. Each JSON
file is a budget verdict with nine samples on success. Each JSONL file
starts with the revision, selected CPUs and binary hashes, then one row
per launch. A missing file, missing launch, or incomplete observation
cannot establish a pass. Raw logs stay on the runner.

Run just the offline controls from the root with
`python -B -m unittest discover -s tests/server/admission/qualification -t .`.
For the [credit proofs and TLC counterexamples](MODEL.md), run the
separate model command there. Neither command starts a server.

To reproduce just the short queue test after building the
[public adapters](../../../library/README.md), use a new output file.

```sh
source env.sh
python tools/netns.py python -B -m tests.server.admission.qualification.aggregate csharp /tmp/limits.json
```

Use `blood` for the native Blood adapter or `rattle` for a current
native handler with a matching verdict. CI explicitly labels its
rustc build `rattle-compat`. This checks source compatibility only.

## How to read the evidence

[Progress](progress.py) reuses the [existing clients](../../../library/idle_slots.py).
The client stays on one CPU. Run each ordinary and traced application
on the other CPU, then on the client's CPU, then reverse all four.
Each launch needs 5,248 incumbent replies on C# or 328 on Blood plus
the waiter. One failure can prevent several later attempts. Keep both
counts. Check overlap with every incumbent at waiter start. Separate
sleep overshoot, verified-reply-to-send pauses and send-to-verified-reply
latency. Only compare worker timestamps on the same socket and run.
The first follow-up has no requested sleep.

* Ordinary .NET uses a process meter. In the traced build the
  [C# join](../busy_gap/validate.py) requires a positive queue observation
  with all slots occupied and separates waiter accept from final reply.
  For joined misses, `before_verify_ms` measures the part of the worker's
  idle wait through selection that preceded the client's previous reply
  verification. A selection alone cannot establish retirement.
* The [Blood join](../blood_busy/report.py) measures admission to a
  worker separately from the time to verify the reply. Check all eight
  owners at waiter start in the traced build. Blood CPU includes server
  startup and exit. The .NET meter covers the workload. Client CPU on
  .NET includes the launch. Compare like windows only. Worker logging
  changes the workload. Ordinary launches cannot establish retirement.
* [Replay](test_progress.py) keeps six failed C# launches out of 16 and
  three failed Blood launches out of eight in the saved whole-GET runs.
  Five include a retirement before the next attempt. The other four
  have no worker trace. The replay also rejects incomplete coverage,
  waiter failure and skipped attempts.

[Aggregate](aggregate.py) samples Linux process descriptors, TCP inodes,
accept queues, resident memory and the high-water mark through reuse.
A response to the free-credit query can precede socket cleanup. Allow
two seconds for each barrier to settle and reject observed excess credit
immediately. Listener numbers 0–3 mean A–D. [Controls](test_aggregate.py)
reject wrong credit, a queue or accepted peer on the wrong listener,
an extra socket, excess descriptors, excess RSS, a falling recorded
maximum and missing barriers. A non-socket descriptor leak below the cap
or an extra socket present since startup can escape.
Balanced misassignment between individual requests can escape an
aggregate meter. Sampling also misses transient changes. This tiny
schedule cannot set deployment memory budgets or bound long-term growth.

These experiments leave [#4](https://github.com/davidfowl/wirelab/issues/4)
open. They neither resolve the earlier losses nor qualify native Rattle,
other traffic mixes or the separate [release gates](../../../../docs/READINESS.md).

## What if the kernel reports a smaller high-water mark?

On Linux 6.18.64 the first native Rattle run and two isolated repeats
at 8fbdc5b all failed the original monotonicity check. The [unaltered
records](results/rattle-8fbdc5b.jsonl) still fail at `joined RSS` on
replay. They show these raw `VmHWM` readings, in KiB.

| Trial | Queued | Joined | Through reuse, largest observed |
|---|---:|---:|---:|
| First | 3356 | 3280 | 3432 |
| Repeat 1 | 3424 | 3356 | 3500 |
| Repeat 2 | 3460 | 3384 | 3536 |

Following [the soak collector](../../../../bench/soak/run.py) and
[#259](https://github.com/davidfowl/wirelab/issues/259), new samples
keep raw `rss_kib` and `peak_kib` from the same status read. Additional
reads before a barrier settles are in `settling_kib` as pairs of RSS
and VmHWM. `observed_peak_kib` records the largest value seen so far.
The collector reports falls in raw VmHWM between barriers. Replay
recomputes the running maximum, checks every raw pair against the same
ceiling and rejects a missing or incorrect maximum. An early excess
still fails even with a correct maximum and all later samples in range.
These observations alone cannot explain why the kernel reading fell.

[New native observations](results/observed.jsonl) used .NET 11 and
Rattle at 9e68dd2 and Blood after the 8270520 merge. All nine barriers
passed on each. The observed peaks were 38,628, 3,536 and 6,224 KiB
respectively. At Rattle join the raw value dropped from 3,468 to 3,392
KiB and the running maximum stayed at 3,468. In a separate checkout
reviewer `native` replayed all three earlier failures and confirmed that
a 49,152 KiB settling sample passes while 49,153 KiB fails. The trace
cannot prove completeness of sampling. Removing a nonmaximum intermediate
sample can leave the recorded maximum unchanged.

## Which socket finished the work?

The [retained build check](retained.py) runs the whole-GET workload
once per first archived example. Use C#'s default 128 slots and set
Blood and native Rattle to eight each. Each client gets one initial
reply, sends the next GET immediately and requests 30 ms pauses between
the remaining GETs. A separate client joins after a 200 ms delay.

Keep the [announced reconnect rule](REUSE.md). Each existing client
must have a verified initial reply before the waiter starts and a send
after it starts. Also require a verified reply on the **original socket**
on both sides of that start. A replacement cannot establish that overlap.
The [offline control](test_retained.py) gives both clients 41 replies
but only one original connection crosses the waiter's arrival.

For this [whole-request schedule](../../../../spec/CONNECTIONS.md#what-waits-when-the-listener-is-full)
check the waiter against one second end to end using nanoseconds.
A rounded 1,000 ms can fall on either side of the threshold. Count
the closing reply on the old connection, even on the last request.
In `closing_replies` the keys are zero-based client indices and the
values are one-based reply numbers. Subtract the first close number
from 41 to count the replacements' replies for that client.

Follow the [archive naming instructions](../../../../evidence/server_build/#can-each-client-reuse-a-connection-to-each-server).
The [RC4 run](../../../../evidence/server_build/b0365fd0/#did-clients-keep-their-original-connections-under-pressure)
used two CPUs and a new output path. The release workflow does not
automatically run this timing check.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
unset BLOOD_EXAMPLE RATTLE_EXAMPLE
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m tests.server.admission.qualification.retained \
  --revision "$revision" --archives "$archives" --output "$archives/busy.jsonl"
```
