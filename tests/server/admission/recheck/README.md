[Connection policy](../../../../spec/CONNECTIONS.md#what-if-input-arrives-during-idle-cancellation) / [#157](https://github.com/davidfowl/wirelab/issues/157)

# Can the reader keep a GET after its idle read was cancelled?

**Yes, if input is already waiting when the worker checks again.** The watcher saw an empty receive queue and claimed the idle stamp. The worker then observed cancellation. With the old [8250733 reader](https://github.com/davidfowl/wirelab/blob/8250733/src/csharp/Wire.cs) even a complete GET waiting at this point could be discarded.

[Wire.Fill](../../../../src/csharp/Wire.cs) samples `NetworkStream.DataAvailable` once in the idle cancellation handler. If true, the sole reader gets one read with its **original header token**. Reusing the retired token cancels that read. Removing cancellation loses the header deadline. Both changes failed the [scripted schedules](../../simulation/ListenerSchedules.cs) in a separate checkout. The slot remains marked for retirement through a failed check or receive. A positive count clears that mark and leaves any suffix to normal parsing.

## Two sides of the last sample

The [Linux TCP driver](run.py) holds the worker after its first cancelled read. One client has verified its first reply. A second client is waiting for the only slot. We deliver either a whole GET or just its first byte. For the split case the client withholds the suffix until the worker **reads** that byte. No client retries.

| When the bytes arrive | Initial read on retry | Original client | Waiter |
|---|---:|---|---|
| [One byte before the sample](fixture/1.log) | 1 | Two verified replies | 151.215 ms from fresh idle mark |
| [Whole GET before the sample](fixture/37.log) | 37 | Two verified replies | 195.207 ms from fresh idle mark |
| [Whole GET after the empty sample](../cancel_window) | No retry | One verified reply, EOF | Served after release |

The first two durations exclude time waiting for the original client to finish. They start at the idle mark **after** the second reply was written. The earlier [#151 schedule](../cancel_window/run.py) now delays shutdown after the new check. A complete request can still arrive in that interval. The listener does not wait for another byte after observing an empty queue.

The scripted transport lets us delay the retry itself. At 100 ms the watcher cancels. At 249 ms the recovery read is still pending. With a 250 ms head deadline it expires one millisecond later. A separate stop also cancels it. A delayed suffix can cross another watcher poll without being retired. Watcher probes and the worker's single check have separate counters.

## What is proved?

[Lean](Recheck.lean) relates the queue test to the presence of any nonempty fragment. For an arbitrary positive receive width it proves that the copied prefix is nonempty, concatenating it with the pending suffix restores the ordered bytes, and the token identity is unchanged. Substituting a different token breaks preservation while the queue theorem still passes. This assumes the cancelled receive consumed nothing, an accurate availability sample, one reader, a live token and a successful receive. It does not verify .NET, the socket implementation or the C# compiler.

[TLC](Recheck.tla) starts at the cancelled read with one slot, one waiting client and one GET arriving whole or in two parts. It explored 47 distinct states with deadlock checking and weak fairness on the combined progress action. Every advancing action moves forward or delivers more bytes. A deadline can abort the receive. Finishing a reply collapses the next eligible idle interval into one step. Waiter progress assumes continued acceptance and no third request. There is no elapsed-time guarantee.

| Changed assumption | Shortest observed counterexample |
|---|---|
| Skip the worker check | Arrival → check drops available input |
| Require every complete GET to survive until shutdown | Empty check → whole GET arrives → shutdown |

## Did this happen without holding the worker?

[One capture under concurrent test load](loaded.jsonl) used the original 128 clients, each attempting 40 follow-ups after a warm request. A separate instrumented run recorded **four 37-byte recovery reads**. [Matching by client port, slot and request order](measure.py) found verified responses for client 90 request 19, client 87 request 19, client 126 request 17 and client 99 request 19. These are zero-based client indices and follow-up numbers. The instrumented build changes timing. These observations cannot explain failures on other connections.

| Whole or split GET | Verified / 5,248 | Failed | Never attempted | Client pause p99, ms | Waiter, ms |
|---|---:|---:|---:|---:|---:|
| Ordinary whole | 5,175 | 3 | 70 | 141.702 | 548.928 |
| Logged whole | 5,187 | 3 | 58 | 131.093 | 840.437 |
| Ordinary split | 5,248 | 0 | 0 | 191.990 | 1,601.151 |
| Logged split | 5,248 | 0 | 0 | 222.585 | 2,134.525 |

The ordinary whole run used 1.656 server CPU seconds, 6,268,824 managed bytes and 46,940,160 bytes peak RSS. The ordinary split run used 2.094 seconds, 7,257,832 managed bytes and 48,123,904 bytes peak RSS. These are separate workloads with different completed work. Two logged failures followed retirement decisions. One ordering and all three ordinary causes are unresolved. Both capture and replay failed the original check. The deliberately short timer was rejected at 16 ticks. [#4](https://github.com/davidfowl/wirelab/issues/4) remains open.

## What repeated without the other test jobs?

The separate idle-slots test originally lost follow-up 16 for client 104. Run alone, all 128 busy clients completed, the slowest of 128 queued clients took 107 ms and 6,400 waits plus 2,560 connections left no extra descriptors.

The [longer repeat](repeat.jsonl) still failed. The ordinary whole-GET launch verified 5,215 replies, lost one and never attempted 32. Its client paused 33.485 ms before the lost request. Without worker events its cause is unknown. The logged whole-GET launch verified 5,177, lost three and never attempted 68. It recorded **three more recovered requests** on the new path. All three failed attempts began after receive shutdown was recorded on their respective sockets, by 12.234, 30.777 and 29.524 ms for clients 5, 8 and 82. Both split launches verified 5,248. No threshold changed.

These are two captures of a timing-sensitive workload. The repeat ran after the other local tests finished on a shared machine. Neither capture measures the frequency of this race in deployment.

## Reproduce

Use the repository root. The retained traces include clock samples on Linux and verified reply times. Replay checks the records. The live test verifies HTTP bytes again. This host denied private network namespaces, so we ran directly with the shared port lock on 18096.

```sh
source env.sh
pkg=tests.server.admission.recheck
d=tests/server/admission/recheck
lean "$d/Recheck.lean"
python -m "$pkg.model"
python -m unittest "$pkg.test_replay"
python -m "$pkg.run" --replay "$d/fixture"
python -u tests/server/simulation/listener.py --controls
python tools/netns.py python -m "$pkg.run" --live
work=$(mktemp -d)
python tools/netns.py python -m tests.server.admission.cancel_window.run --keep "$work/window"
python -m tests.server.admission.cancel_window.proof "$work/window"
```

For a fresh load capture, keep the output even on failure. The extract retains per-run counters, misses and matched recoveries. Reconstructing the full client and worker histories requires a fresh run.

```sh
dotnet build examples/csharp -c Release
work=$(mktemp -d)
python tools/netns.py python -m tests.library.busy_progress --keep "$work/busy"
python -m tests.library.busy_progress --replay "$work/busy"
python -m tests.server.admission.recheck.measure "$work/busy" > "$work/summary.jsonl"
```

## Does the new await allocate on ordinary reads?

We built the Release [allocation probe](../../../../bench/csharp) from 8250733 and kept its executable fixed. We swapped only Http11.dll, trying 8250733 then 093d854 and reversing order for the second pair. On SDK 11.0.101 with tiering disabled, all four launches reported the same managed bytes for 8,192 requests per schedule. Inline reads allocated 4,324,352 bytes. Suspending at the first read, at a field, or at both allocated 4,405,248 bytes in each case. These are in-process reads. They do not exercise the extra socket query or measure throughput.

```sh
source env.sh
work=$(mktemp -d)
for rev in 8250733 093d854; do
    mkdir "$work/$rev"
    git archive "$rev" global.json src/csharp bench/csharp | tar -xC "$work/$rev"
    (cd "$work/$rev" && dotnet build bench/csharp -c Release -o output)
done
cp -r "$work/8250733/output" "$work/probe"
for rev in 8250733 093d854 093d854 8250733; do
    cp "$work/$rev/output/Http11.dll" "$work/probe/"
    DOTNET_TieredCompilation=0 dotnet "$work/probe/AllocationProbe.dll" --suspended-reads
done
```
