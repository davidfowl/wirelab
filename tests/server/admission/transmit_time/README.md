# Did the follow-up leave before idle retirement?

**In two losses the client started the send attempt before retirement,
but Linux timestamped transmission after the server shut down its send
side.** That distinction was missing from [the earlier post-send
measurement](../sleep_return). These are new observations on the same
connection as the recorded server events. They cannot date older losses.

## Two whole GETs that ended in EOF

Times in ms relative to the follow-up attempt in [repeat, launch
1-observed-tx](repeat.jsonl). The indices are zero-based. The first GET
is request 0. The close marker follows a successful Shutdown(Send).

| Event | Client 74, request 16 | Client 105, request 16 |
| --- | ---: | ---: |
| Previous reply verified | −156.997 | −253.184 |
| Attempt | 0 | 0 |
| Candidate before successful compare-exchange | 107.143 | 4.272 |
| Retirement result logged | 107.144 | 4.276 |
| Send shutdown logged | 125.015 | 17.841 |
| Earliest transmission | 140.955 | 46.105 |
| Python sample after sendall | 141.113 | 46.131 |

Both clients had already taken over 100 ms since verifying their previous
reply. The Linux software transmit interval begins at least 15,939,965 ns
and 28,263,574 ns respectively after the shutdown marker. The other three
timestamped losses had their attempts after send shutdown. None of the
five establish that the worker ignored available input.

[Lean](Order.lean) checks the strict order for any retirement in the
candidate-to-result interval and any transmission in its clock bounds.
A marker before a Python call does not determine when the thread entered
the kernel. A software TX stamp does not establish peer receipt. Neither
measurement isolates time spent waiting for CPU, in the interpreter, or
in the socket implementation.

## How much can move across the send sample?

[Controls](controls.json) placed a 130 ms hold on either side of a 37-byte
GET. Holding before the send took 130.481 ms to reach transmission, then
about 0.023 ms to the post marker. Holding after the send took about
0.004 ms to transmission and 130.142 ms more to the marker. Reading the
error queue followed the marker in both arms.

The [first](first.jsonl) and [repeat](repeat.jsonl) captures had 68
timestamped follow-ups with at least 100 ms between attempt and post
sample. For 44, at least 100 ms elapsed before TX. For 23, at least
100 ms elapsed after TX. One interval reached 100 ms without either
side independently reaching that lower bound. An interval may straddle
the post marker. The checker permits TX after the marker.

## What happened under load?

Each cell below covers four launches, 128 clients per launch, one warm
request and 40 follow-ups per client. The requested sleep was 30 ms.
The waiting client has its own connection. Both arms use the same private
.NET worker probe within each capture. Plain clients have no TX observer.
In the split schedule each nonfinal write includes the next request's G.

| Capture | GET | Client | Verified | EOF | Unattempted | Client / server CPU ms | Pause / reply p99 ms | Queue poll to accept / accept to reply ms |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | Whole | Plain | 20,872 | 6 | 114 | 756 / 737 | 61.37 / 35.87 | 987.09 / 3.19 |
| First | Whole | TX | 20,992 | 0 | 0 | 1,094 / 761 | 171.08 / 72.43 | 1,009.18 / 0.46 |
| First | Split | Plain | 20,992 | 0 | 0 | 1,148 / 918 | 183.76 / 201.57 | 1,443.17 / 3.97 |
| First | Split | TX | 20,992 | 0 | 0 | 1,318 / 892 | 270.23 / 62.68 | 1,288.31 / 2.12 |
| Repeat | Whole | Plain | 20,947 | 5 | 40 | 704 / 557 | 59.60 / 20.27 | 880.77 / 7.98 |
| Repeat | Whole | TX | 20,866 | 5 | 121 | 991 / 731 | 125.71 / 15.34 | 1,046.08 / 0.45 |
| Repeat | Split | Plain | 20,992 | 0 | 0 | 741 / 656 | 51.09 / 15.01 | 989.07 / 0.34 |
| Repeat | Split | TX | 20,992 | 0 | 0 | 993 / 630 | 88.44 / 23.35 | 1,050.44 / 0.55 |

Times are separate medians of launch values. Pause starts at verification,
reply time at attempt, or suffix attempt in the split case. The first
follow-up has no requested sleep and is excluded from pause percentiles.
A positive queue poll bounds one part of the wait. All 32 waiters
finished in 539–1,714 ms. The one-second idle admission test has a
different workload. No thresholds were changed. The 16 EOFs and 275
unattempted requests keep the busy-client gate open.

The observer changes scheduling. CPU cost includes the probes. The native
compiler bootstrap ran concurrently and the cgroup throttle counter did
not advance during these windows. We used Linux x86-64, two separate
CPUs, Python 3.12.14 and the .NET 11 SDK. The temporary builds have
different digests across captures ([first](first.json), [repeat](repeat.json)).
Do not attribute differences between launches to one cause.

## Reproduce #179

```sh
source env.sh
pkg=tests.server.admission.transmit_time
python -m "$pkg.saved"
python -m unittest "$pkg.test_tx" "$pkg.test_report"
work=$(mktemp -d)
python tools/netns.py python -m "$pkg.run" --keep "$work/data" --cpus 2 4
python -m "$pkg.run" --replay "$work/data"
```

Choose two available CPUs. This host denied network namespaces. The runs
used the shared lock for port 18096 without the launcher. Live capture and
raw replay exit nonzero on any lost reply or incomplete evidence. The
saved command checks retained observations and reports the losses. It
cannot reconstruct every raw event or validate unretained distributions.

[The client](tx.py) requests Linux software TX timestamps, TCP byte IDs
and timestamp-only error records. It drains before the blocking read
because a queued notification can make a timed recv poll spin. A late
notification can still perturb that read. The ordinary driver records
the post sample before this drain. [Replay](report.py) requires one
matching final byte ID per write. A split ID can identify the next G.
A G sent ahead of its suffix must precede the verified reply for that
successor when one exists. Missing, duplicate or unexpected IDs invalidate
the timing evidence.

Reviewer replay151 reproduced the repeat summaries byte for byte from the
raw data at 237a814. The reviewer found that moving a split G past the
successor reply escaped replay. Both raw captures replayed with the
tighter bound without changing any measured interval or loss. A summary
can also omit crossing witnesses if its counters are rewritten. The
retained files now have digests to catch drift. Their completeness still
depends on the original capture and raw replay.

As in [the receive experiment](../receive_stamps), the wall-to-monotonic
offset must remain constant within each launch. Two clock brackets bound
it under this assumption. Their overlap cannot prove clock stability.
The application, kernel, event probe, Python join and interpretation of
the TCP identifiers remain trusted. Lean verifies the interval arithmetic
and byte numbering under those assumptions.
