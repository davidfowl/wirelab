# How often does Rattle box the same upload again?

**Keep the current ownership transfer.** None of 225 successful 4 MiB
uploads on loopback needed even a first box. This includes 72 uploads
competing with twenty clients. Reusing a box could save nothing on
those requests. In six deliberately paused uploads the second park
did occur and accounted for 296 B of requested storage per upload.

This [#361](https://github.com/davidfowl/wirelab/issues/361) diagnostic
follows [the reader trial](../upload_reader/) for
[#257](https://github.com/davidfowl/wirelab/issues/257).
It uses an **instrumented native Rattle O3 build without a proof verdict**.
No change to the shipping implementation or to its verification targets.

## What was counted?

At [e97c1911](https://github.com/davidfowl/wirelab/tree/e97c1911/src/rattle/src)
a worker hands an unfinished buffered upload back to the listener via
[`leave`](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/lib.rs#L399-L406).
[`Slot::keep_upload`](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/room.rs#L314)
puts the state in a fresh box. The next visit takes the contents out.
A worker that has to [park the same body again](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/lib.rs#L1446-L1460)
could reuse that box instead. The first park would still need an owner.

The [disposable patch](meter.patch) counts each completed
`Box::new(upload)` publication in the slot. A second observation after
`leave` counts fixed bodies separately by whether this request resumed
an existing upload. The flag is local to one request iteration. It
resets before the next request on the connection. A reply resume cannot
enter the body park branch. The two totals have to agree at each check,
so another kind of box would invalidate the run.

Native `size_of::<Upload>()` was 296 B. That is the requested object
size. An event says nothing about a fresh system allocation, allocator
rounding, the buffers owned by that object, peak RSS or retained pages.
The observer adds atomic operations on the park path and its own GETs.
There are no CPU or latency claims from these runs.

## Work and controls

| Schedule | Fixed uploads | First boxes | Repeat boxes | Repeat payload |
|---|---:|---:|---:|---:|
| One 4 MiB upload at a time | 9 | 0 | 0 | 0 B |
| Eight together, each sends after its grant | 72 | 0 | 0 | 0 B |
| Eight together, wait for all grants and zero credit | 72 | 0 | 0 | 0 B |
| Same, with twenty clients doing two GETs each | 72 | 0 | 0 | 0 B |
| Forced pauses during one 64 KiB upload per start | 6 | 6 | 6 | 1,776 B |

[Three starts](events.json) each run three rotations of the first
three schedules. [Three further starts](contended.json) each run
three rounds of the fourth. They use the same executable and the
[soak defaults](../../../run.py) of 64 workers, 32 MiB of budget,
a 4 MiB body limit and two-second timeouts. The competing clients use
the [fixed driver's](../../retention/fixed.py) marker and 1,000,000-byte
download. Only the successful traffic is included. This subset omits
the refusal probes and the original quiet and peak checks.

Each start begins with a GET that must leave the counters at zero.
Next the driver withholds data until it observes a body parked at
16,384 bytes, then at 32,768 bytes. It checks that 64 KiB stays
charged at both stops before completing the upload. That sequence
forces the repeat path without relying on how TCP splits a send.
The ordinary schedules introduce no such pause. The first read can
wait [up to 100 ms](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/phase.rs#L27)
under suitable conditions. Loopback traffic need not exercise parking.

The driver checks lengths and checksums, a marker on the same socket
after each upload, full credit after each wave and a graceful stop.
The large body is the fixed driver's all-zero fixture. Its checksum
cannot distinguish equal-length rearrangements of zeros. The forced
upload uses a varying pattern. Each record contains cumulative
`[object bytes, boxes, first, repeat, most recent parked length]`.
Snapshots are separate loads. The forced checks sample a paused single
body and all other comparisons use completed waves. The most recent
length is not a history of individual uploads.

The original and contended captures reproduced byte for byte when
another agent ran the same executable in reverse schedule order. The
final driver reproduced them again after adding the paced series.

## What changes on a slower link?

In [four new launches](paired_gaps.json) the client sent a 64 KiB body
in four 16 KiB writes, rotating the order of the requested delays. The
client slept between writes without waiting for a server counter. These
are requested client delays. TCP delivery and scheduling can vary. Each
upload had a checked checksum, a successor on the same socket and a
check of the restored budget.

| Delay | Uploads | First boxes | Repeat boxes | Repeat payload across four uploads |
|---|---:|---:|---:|---:|
| 10 ms | 4 | 0 | 0 | 0 B |
| 40 ms | 4 | 4 | 0 | 0 B |
| 75 ms | 4 | 4 | 5 | 1,480 B |
| 150 ms | 4 | 4 | 8 | 2,368 B |

The initial [read wait](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/room.rs#L519-L551)
is spent across reads. A [resumed body](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/room.rs#L437-L444)
can give its worker back immediately when no bytes are ready. A single
pause can require ownership without offering a chance to reuse the box.
At 150 ms the maximum observed opportunity was two repeats, or 592 B
per upload. This is a useful target for a workload with many paced
uploads. It cannot explain the memory left behind by the ordinary
uploads here. Keep the fixed path as it is for #257. No change to
deadlines, worker availability or admission was tested.

## Replay and reproduce

From the repository root on Linux x86-64, with the pinned toolchains
installed, replay the checked-in records and run the negative controls.

```sh
source env.sh
m=bench.soak.rattle.worker_recovery.upload_box
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
```

For fresh measurements, serialize access to the shared Bazel
`paths` output directory and run one listener experiment at a time.
The [builder](build.py) checks the pinned compiler digest and patches a
temporary Git archive. The compiled probe has SHA-256
`b694a440c7b76e04ffda52ecfa3b628caf58a64d24497996f6b1315afff298ba`
in these captures. Each capture hashes the executable before and
afterward. The host denied network namespace creation, so the recorded
commands used ephemeral loopback ports directly under the timing lock.

```sh
out=$(mktemp -d)
python -B -m "$m.build" "$out/build"
python tools/netns.py python -B -m "$m.capture" "$out/build/box_probe" > "$out/events.json"
python tools/netns.py python -B -m "$m.capture" "$out/build/box_probe" --contended > "$out/contended.json"
python tools/netns.py python -B -m "$m.capture" "$out/build/box_probe" --paced > "$out/paired_gaps.json"
python -B -m "$m.report" "$out"
```
