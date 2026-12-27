# Which calls do the stores make on reused connections?

Local rule for [#297](https://github.com/davidfowl/wirelab/issues/297).
Count Linux system call **entries** from the server and its workers during
exactly 200 verified GETs. Use the scale client's four senders, FIFO of
open connections, path, status, length and byte checks. Reject a reconnect.
Exclude startup, PUT, warmup, client calls and teardown. A wait that started
before the window does not count, even when it wakes inside the window.
A wait started inside counts once, even when it returns later.

Expect one or more successful reads and sends per GET on these non-pipelined
connections. Check whether Blood makes extra calls compared with native
Rattle and whether more calls actually predict the known CPU ordering.
Tracing changes scheduling. These are diagnostic counts, never timings.

## What the count ruled out

**Blood had fewer calls than nginx in every batch and higher CPU per GET
in the [earlier scale trials](https://github.com/davidfowl/wirelab/blob/ee8cca7b/bench/scale/trials.csv).**
Counting calls cannot rank these builds by that CPU result. Profile before
changing parsing, copying or idle waits. No production code or gate changed.

Median server entries per GET across three batches of 200. Four connections
unless noted. Each cell gives Blood / native Rattle / nginx with four workers.

| Reply | Immediately after warmup | After 250 ms | Independent, after 250 ms |
|---|---|---|---|
| 3 B | 2.805 / 4.010 / 7.030 | 2.645 / 4.040 / 6.995 | 2.510 / 4.035 / 6.990 |
| 64 KiB | 2.985 / 4.035 / 6.985 | 2.850 / 4.060 / 6.885 | 2.760 / 4.040 / 6.990 |
| 3 B, 100 open | 5.570 / 4.050 / 6.855 | 5.165 / 5.280 / 6.785 | 5.150 / 5.000 / 6.860 |

- **Blood.** In the [buffered and paired paths](../../../src/blood/application.blood#L653-L671)
  we counted 200 `sendto` entries for small replies or 200 `sendmsg`
  for 64 KiB. At 100 open the first paused series had 198–199
  `recvfrom/EAGAIN` per batch, against 13–49 at four connections.
  [Checking for the next request](../../../src/blood/idle.blood#L45-L88)
  before waiting can save a wait when data is ready. With more resting
  connections almost every attempt would block. We also see roughly one
  `F_GETFL` and one `epoll_pwait2` per GET there. The counts cannot
  assign all of them to that path or price the wait.
- **Rattle.** At four connections the paused runs show about one read,
  one `sendmsg` and two socket timeout settings per GET. See the
  [read budget](../../../src/rattle/src/phase.rs#L187-L212) and
  [write budget](../../../src/rattle/src/lib.rs#L283-L299).
  At 100 open the paused Blood/Rattle order **reversed on replay**.
  Rattle's first three batches had 18, 149 and 0 polls. The second three
  had none. A 250 ms pause crosses the 100 ms first-read probe interval.
  Reads can include waits that later return EOF. Counting a read for
  every request inside this window was a bad expectation. One immediate
  batch had 197 Rattle reads for 200 checked replies.
- **nginx.** The [scale configuration](../../scale/run.py#L37-L51) uses
  a file store. We saw open, stat, header write, file send and close,
  plus receives and event waits. The [pinned Linux chain](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_linux_sendfile_chain.c#L160-L206)
  can use `writev` for memory and `sendfile` for file buffers. We counted
  200 of each in every batch. The [upstream test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/ssi_delayed.t#L43-L77)
  checks response completion with a chunk limit. We read it only. It
  prescribes no syscall count. The [Blood](../../../comparison/boundary/blood/main.blood#L55-L79)
  and [Rattle](../../../src/rattle/examples/store.rs#L39-L44) stores copy
  bytes from memory. User-space copies are invisible here.

## What was checked

[First capture](counts.jsonl) and [independent_wave's repeat](review.jsonl)
on 7a271bbc used the same host and binaries in separate checkouts.
The temporary Go source adds a pause and two wall-clock marks around
the existing batch. The client checks each response. We discard its
timings and count only the server process tree in that half-open interval.
One warmup GET per connection on average, four senders, no timed trial,
no churn and no slow clients. Setup work can continue inside the window.
Four immediate Blood batches still included `clone`. Neither paused
series saw one. The pause also changes peer readiness.

The counter assumes complete per-thread strace output, Linux x86-64 and
a shared realtime clock without steps. Error suffixes describe eventual
returns. An entry without an error suffix can still return zero. We cannot
attribute each entry to a specific request. We retained counts by call, not raw traces. The unit tests catch
shifted boundaries, an extra retry, a missing batch, duplicate data and
a missing send. Changing only a returned byte count passes the counter.
The Go client independently checks status, length and every body byte.

[Replay](check.py) passes the observed batch totals and ten historical
CPU samples per server and shape to [Lean 4.19](Order.lean).
For 16 of 18 comparisons, a nondecreasing score of median call count
cannot reproduce the higher historical Blood CPU median. The other two
are the immediate and independent 100-open comparisons with Rattle.
Swapping the two complete three-batch vectors for paused 3 B Blood and
nginx made Lean reject the ordering premise. Swapping only the first
pair leaves the medians ordered. Python also checks each Blood/nginx
pair separately. Reviewer `native_build` reproduced the proof and
four tests at ac1ed53a before that extra pair check. The proof assumes the extracted numbers and units.
It covers no code path, scheduling guarantee or causal relationship.
The host denied even self-only task-clock events with and without kernel
samples. See the [subsequent CPU study](../profile/) for uninstrumented timings,
software profiles and the remaining limits on attribution in #297.

## Reproduce

Run from the root with the [store builds](../../../comparison/boundary/README.md)
and [pinned nginx build](../../../comparison/boundary/build-nginx.sh).
The recorded server sources were da6a7ced. Blood 0.0.19 (5e13f0cd)
passed check, lint and build. The native Rattle 3237c149 store was
reused from 9e15a007 after checking the identical src/rattle tree and
build graph. The nginx 1.31.12 build tree matched the pinned sources.
The unprivileged master ignored the user directive. Four workers ran.
Go 1.27.5 and strace 6.13 on Linux 6.18.64, four CPUs of quota.

```sh
source env.sh
python -B -m unittest bench.blood.syscalls.test_counts
python -B -m bench.blood.syscalls.check
for ms in 0 250; do
  python tools/netns.py python -B -m bench.blood.syscalls.run \
    --nginx "$out/nginx/objs/nginx" --pause-ms "$ms" > "new-$ms.jsonl"
done
```

Use `--rattle PATH` for a native store outside bazel-bin. This host denied
namespace creation. We ran serially with exclusive ports 18124, 18126
and 18127 as allowed by CONTRIBUTING. Run the first two checks offline.
Keep the capture out of CI and separate from overnight load results.
