# Does room in TCP free a Blood worker?

## Expectation before measuring

Follow [the six-reader experiment](../PRESSURE.md) through the public
Blood listener. The local requirement for this comparison is that a
stateless GET on a separate warm connection completes within 200 ms of
sending, while readers remain paused. This is a diagnostic window,
not an existing release gate. In every arm require the original body
on each connection, then a successful successor there, consistent with
[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3)
and [§9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3).

[ServerOptions](../../../../../../src/blood/listener.blood) defaults
to eight workers. I expect seven paused 1 MiB responses to leave a worker
available and eight to delay a ninth response. A 4 KiB response should
fit comfortably in the default transmit queue. Compare an inherited
listener with no overrides to one requesting a 2 MiB send buffer, using
the same executable. With room for the whole 1 MiB response I expect
service to resume even with eight readers paused. At 4 MiB per response
I expect to lose that advantage. This moves pending output into TCP
and might cost more CPU or memory. It does not change the worker count,
deadlines or the CPU target in [#297](https://github.com/davidfowl/wirelab/issues/297).

## What changed

Use the [boundary handler](../../../../../../comparison/boundary/blood/main.blood)
unchanged. The [builder](build.py) copies the library into a temporary
workspace and replaces only the application entry point with the
[activation example](../../../../../../tests/library/activation/blood/main.blood)
adapted for the store and default workers. One parent binds a fresh
loopback socket and passes its descriptor to
[listen_on_gracefully](../../../../../../src/blood/shutdown.blood#L270-L280).
No system setting changes. The alternative needs an activating parent
that can set SO_SNDBUF before listen. The ordinary port-only launch
cannot select it via ServerOptions.

The [earlier pinned nginx comparison](../../../#follow-up-experiment)
links the sendfile chain and delayed-output test. They motivate checking
completion after partial output. A file and this mutable in-memory
handler have different ownership costs. No nginx code or upstream tests
ran here. The [experimental direct writer](../DIRECT.md) is absent too.
Its memory results cannot predict the effect of this socket setting.

## Findings at 3fd20507

**Keep automatic sizing.** More queue space let a separate request
finish at one boundary, at the cost of about 6.86 MiB extra outstanding
TCP data across eight connections. At the next size it cost another
25.5 MiB over default without helping the probe. A deployment with
bounded replies and a separate socket memory budget could test this
setting. It does not solve pending output in general.

[Raw samples](trials.jsonl), four paired rounds in alternating order.
Each row has four fresh processes. Timely counts completed independent
GETs by 200 ms. Partial counts replies with evidence of incomplete
handoff. TX sums the paused server queues in KiB. PSS is the change
in server KiB from warm to paused. Costs are medians.

| Readers × bytes | SO_SNDBUF request | Timely | Partial | TX | PSS | Server µs/GET | Driver µs/GET |
|---|---|---:|---:|---:|---:|---:|---:|
| 8 × 4 KiB | default | 4/4 | 0/32 | 0 | 42 | 142 | 819 |
| 8 × 4 KiB | 2 MiB | 4/4 | 0/32 | 0 | 74 | 214 | 854 |
| 7 × 1 MiB | default | 4/4 | 28/28 | 934 | 7,226 | 1,652 | 5,416 |
| 7 × 1 MiB | 2 MiB | 4/4 | 0/28 | 7,079 | 6,154 | 2,585 | 7,820 |
| 8 × 1 MiB | default | 0/4 | 32/32 | 1,067 | 7,286 | 1,559 | 5,111 |
| 8 × 1 MiB | 2 MiB | 4/4 | 0/32 | 8,090 | 6,222 | 1,451 | 5,324 |
| 8 × 4 MiB | default | 0/4 | 32/32 | 1,067 | 32,849 | 4,254 | 15,013 |
| 8 × 4 MiB | 2 MiB | 0/4 | 32/32 | 27,209 | 32,834 | 7,307 | 18,740 |

The small control had no queue pressure. Its four paired server CPU
ratios were 0.95, 1.33, 1.56 and 0.28. Every workload reversed at
least once. Both processes shared CPU 1 on a busy build host. The CPU
clocks run separately from before the paused GETs to after all replies,
including the independent response, queue sampling and one successor
per reader. Divide by 15 or 17 GETs. These mixed batches are unsuitable
for judging the original scale target. PSS excludes kernel queues and
does not count allocations or bound peaks. TX counts outstanding data,
not the kernel's memory charge. Linux reported 16 KiB and 4 MiB on
the **listener** respectively. Neither reports an accepted socket's
capacity, and TCP can autotune in the default arm.

Reviewer `shutdown_review` [rebuilt and repeated the run](repeat.jsonl)
from a separate 3fd20507 archive on CPU 4. The binary hash, timely and
partial counts and median TX all matched. At eight 1 MiB readers the
slowest timely probe was 7.290 ms. Median server µs/GET moved from
1,838 to 2,089, reversing the first run. At eight 4 KiB readers the
repeat moved from 681 to 128 µs/GET, also reversing the first run.
The reviewer showed that equivalent socket settings in both arms
passed structural replay. Replay now warns if they match. An arbitrary
well-formed binary digest still passes the format check.

After merging the client changes from ba3ab0a0, a fresh server build
at 7f40b62e had the same generated main and a different binary.
The [integration check](integrated.jsonl) again matched all timely
and partial counts. With eight 1 MiB readers its median server cost
rose from 1,321 to 2,842 µs/GET. The raw file identifies this binary.

## Interpretation and controls

- Each process receives a PUT then a warm GET. Clients pause after the
  response head and 64 bytes using the [existing sampler](../pressure.py)
  with 16,384 byte receive buffers and 1,012 byte MSS here. All 248
  paused replies matched and took a successor on the same connection.
  A repeating pattern cannot detect swaps of identical aligned blocks.
  Every process reported a graceful drain.
- A stateless GET on the warm connection avoids the map lock. Measure
  from just before send through reading and checking the three-byte
  response. At eight 1 MiB readers all four timely replies took at most
  0.312 ms. A null time means select returned without readiness. The
  response was then verified after resuming readers, without timing
  late completion. A readable prefix can keep receive waiting until
  its socket timeout. Late completion still misses the 200 ms window.
  The driver recorded send, wake and first drain offsets separately,
  up to 2.144, 235.130 and 440.142 ms. This observes client progress,
  without directly tracing worker assignment.
- Before draining, sample the server transmit queues and then unread
  bytes at each paused peer. Under the [queue assumptions](../PRESSURE.md),
  [Snapshot.handoffBound](../Snapshot.lean) proves that a sum including
  the 64 consumed bytes below the body size implies incomplete handoff.
  With eight 1 MiB replies the bound changed from 149,695 to 1,048,576.
  Equality cannot establish completion. At 4 MiB even the larger setting
  gave bounds at most 3,497,391. Those controls distinguish application
  output still owed from clients merely waiting to read.
- Replay rejects a missing peer, changed placement, reordered pairs
  and impossible clocks. Tests hold the saved observations fixed.
  The [report](report.py) shows new results even if the hypothesis
  fails. Neither check authenticates a capture, inspects the runtime
  scheduler nor rules out a different outcome on another kernel.

## Reproduce

Linux 6.18.64, Blood 0.0.19. From the repository root, replay first.
New measurements use exclusive ephemeral ports. This host denied
unshare, so the original capture ran directly on private loopback.

```sh
source env.sh
m=bench.blood.profile.copy.snapshot
python -B -m unittest "$m.listener.test_report" "$m.test_direct"
python -B -m "$m.listener.report"
python -B -m "$m.listener.report" bench/blood/profile/copy/snapshot/listener/repeat.jsonl
python -B -m "$m.listener.report" bench/blood/profile/copy/snapshot/listener/integrated.jsonl
lean -DwarningAsError=true bench/blood/profile/copy/snapshot/Snapshot.lean
work=$(mktemp -d)
taskset -c 1 python -B -m "$m.listener.build" "$work/store"
python tools/netns.py taskset -c 1 python -B -m "$m.listener.run" "$work/store" > "$work/trials.jsonl"
python -B -m "$m.listener.report" "$work/trials.jsonl"
```

The original build printed these SHA-256 hashes. The input covers
library and boundary sources before substitution. The generated main
also captures the activation shell.

```text
input   98254a7adc085c0a29335907f93254d16c60f83429522f246bf7d492a55a1331
adapter 19fe5e4e061df8c50f642bf78d8076776429f0a7e676333820e8eeeae2f9a3f3
binary  605f9d056fff5ea48a5904cfb1ea67075a8bdb9f3a6090aa8cc7803dd827d52e
```
