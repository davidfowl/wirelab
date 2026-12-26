# Do smaller intermediate vectors explain the remaining growth?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Probe order and limits](../)

RFC 9112 §6.3 requires the entire declared body. For the local buffered
handler, charge the same length at admission and buy that many slots
only on the first positive fixed slice. Keep growing chunked bodies on
demand. A GET or a body with no payload must make no new reservation.
The handler must receive the same bytes and return all credit.

Compare the original probe with that one change in alternating order,
on fresh processes. Hold back the last byte as before. Expect exactly
32 MiB of slots during the pause. If temporary vectors explain the
growth after the final buffer is returned, the new build should stay
within 10% between quiet readings even when the control worker releases
memory after every wave. Keep cold measurements, the 64 MiB peak
allowance and the original response deadlines.

## What did the paired starts show?

**Reservation reduced peak and final quiet RSS in all 12 pairs.**
With incremental growth, releasing memory during the pause coincided
with an RSS drop in 32 of 36 calls. With reservation it fell in zero
of 36. After the successors, both policies showed the same 32,800 KiB
drop in every release call. This supports a contribution from temporary
storage during growth. It cannot identify individual allocations.

With no release or a release while paused, all eight reservation starts
stayed within 10% growth. With release after recovery, **all four missed**.
Three rose from 4,288 to 4,868 KiB and one from 4,236 to 4,868 KiB.
The smaller starting value amplified a 580–632 KiB increase. Without
release, the reservation starts retained over 37,000 KiB. Their absolute
increases were similar. Keep the original limit and the
[earlier mixed and small-body misses](../../fixed_length/).

Each cell gives incremental growth / reservation. Control skips release,
live calls it while paused and free calls it after recovery. First runs
are in [records](records/). Reviewer `independent_wave` repeated them
from 55c53be2 on the same host and binaries in [review](review/).
Even starts ran incremental first. Odd starts reversed that order.

| Series | Start and release | Final quiet KiB | Growth % | Peak KiB | Active server µs per reply | Max GET dispatch ms | Worst GET p99 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| records | 0 control | 51,476 / 37,668 | 19.4 / 1.7 | 51,476 / 37,668 | 4,251.97 / 5,043.6 | 4.3 / 6.54 | 4.71 / 6.69 |
| records | 1 live | 50,972 / 37,668 | 20.5 / 1.6 | 51,744 / 37,668 | 7,388.87 / 4,295.29 | 3.48 / 2.46 | 8.34 / 3.63 |
| records | 2 free | 17,392 / 4,868 | 88.2 / 13.5 | 50,192 / 37,668 | 5,317.97 / 5,187.85 | 1.8 / 5.24 | 12.97 / 5.31 |
| records | 3 free | 17,412 / 4,868 | 67.0 / 13.5 | 50,212 / 37,668 | 8,932.64 / 5,075.2 | 8.35 / 1.79 | 10.15 / 2.24 |
| records | 4 live | 49,684 / 37,668 | 16.6 / 1.8 | 52,128 / 37,668 | 9,971.36 / 4,780.31 | 11.24 / 2.66 | 12.16 / 3.28 |
| records | 5 control | 58,380 / 37,664 | 34.8 / 1.6 | 58,380 / 37,664 | 5,666.66 / 3,831.03 | 1.99 / 100.97 | 7.88 / 37.27 |
| review | 0 control | 58,648 / 37,668 | 32.6 / 1.6 | 58,648 / 37,668 | 3,186.79 / 7,791.42 | 5.56 / 4.11 | 12.79 / 6.47 |
| review | 1 live | 50,724 / 37,668 | 19.0 / 1.8 | 52,500 / 37,668 | 8,505.14 / 8,992.03 | 4.68 / 6.34 | 7.44 / 7.15 |
| review | 2 free | 17,916 / 4,868 | 77.2 / 14.9 | 50,716 / 37,668 | 7,194.54 / 8,001.78 | 2.93 / 4.83 | 2.93 / 5.18 |
| review | 3 free | 18,160 / 4,868 | 74.5 / 13.5 | 50,960 / 37,668 | 6,822.69 / 5,201.41 | 3.16 / 2.12 | 6.18 / 2.77 |
| review | 4 live | 49,448 / 37,668 | 16.1 / 2.0 | 57,124 / 37,668 | 6,803.33 / 3,891.54 | 3.63 / 2.62 | 5.73 / 3.79 |
| review | 5 control | 57,640 / 37,664 | 29.0 / 1.6 | 57,640 / 37,664 | 4,689.83 / 5,337.01 | 1.3 / 3.66 | 2.98 / 4.33 |

Both captures exited 1. All 12 incremental starts exceeded 10% growth.
All 7,776 counted replies passed. Every one of 72 quiet readings found
32 MiB of credit, 67 threads and two sockets. No sampled peak exceeded
the allowance. Sampling gaps reached 147.5 ms. A transient peak could
fall between observations. Server CPU per reply fell in five pairs in
the first series and two in the repeat. Client dispatch took up to
100.97 ms before the timed GET even started. CPU includes control work.
Keep this experimental. The fixed pauses cannot qualify ordinary mixed
traffic, sustained load or a speedup.

## What changed?

Apply [the same probe](../probe.patch) to both builds. Only the second
gets [reserve.patch](reserve.patch), which copies the optional length
into `pending` before the loop. [RequestBody.step](https://github.com/davidfowl/wirelab/blob/7c5ab660/src/rattle/src/request_body.rs#L48-L70)
calls its callback only for positive decoded data. The first callback
takes the option. The fresh vector is still empty then. No later
callback can replace it. With chunked input the option starts empty.
This changes neither admission nor which connection owns each request.

[FirstSlice.fixed](../../fixed_length/FirstSlice.lean) gives the expected
slot count at **any** prefix under the pinned growth model. The same
file checks no data and chunked input. [First.bounded](../../allocation/First.lean)
shows the fixed branch preserves the concatenated bytes, assuming
successful allocation, no arithmetic overflow and a decoded length
within the grant. The proof for full reservation applies only to the
fixed branch here. Neither file proves compiler output or predicts RSS.

The [TLC schedule](../model/) still applies because the collector adds
no new synchronization. Each worker records capacity only when waiting
for its last byte. All measured prefixes had the same aggregate capacity.
That observation alone cannot tell an eager allocation from first data,
or even distinguish incremental growth by this point. [The tests](test_compare.py)
reject reversed build assignments, overlapping measured traffic and a
repeated executable. An injected first failure still runs all 12 starts
and preserves a failing exit status.

## How to reproduce

Use separate clean copies of 7c5ab660. Apply the [parent patch](../probe.patch)
in each and then the reservation patch only in the second. Build the
native `:soak` targets as [above](../#reproduce). Reviewer `native_build`
replayed the pinned actions and compared both native executables to
their compiler verdicts. Rattle source was identical between 5d74852f
and 7c5ab660. Both used the same cached components. Independent
bootstrap and unrelated allocators remain outside this comparison.

```sh
source env.sh
d=bench/soak/rattle/worker_recovery
p=bench.soak.rattle.worker_recovery
f=$d/live_buffer/first_slice
t=$p.live_buffer.first_slice
tmp=$(mktemp -d)
mkdir -p "$tmp/$d/burst"
lean -DwarningAsError=true -o "$tmp/$d/burst/Capacity.olean" "$d/burst/Capacity.lean"
LEAN_PATH="$tmp" lean -DwarningAsError=true "$d/fixed_length/FirstSlice.lean"
lean -DwarningAsError=true "$d/allocation/First.lean"
python -B -m unittest "$t.test_compare" "$p.live_buffer.test_replay"
python -B -m "$t.compare" "$f/records"
python -B -m "$t.compare" "$f/review"
```

For a fresh capture, set `grow` and `reserve` to the two verified executable
paths. Verify each source tree and record its executable SHA-256 separately
before running. Use [builds.json](builds.json) for these exact executables.
For a different build supply a separate file in that format with `--builds`
both at capture and replay. Changing the file and the archive together
can still mislabel a comparison. The clock checks order the first upload
connect through the last probe in each start. They do not time process
startup or exit.

```sh
python -B tools/netns.py python -B -m "$p.fixed_length.routes" "$grow" "$reserve"
python -B tools/netns.py python -B -m "$t.compare" "$tmp/pairs" --capture "$grow" "$reserve"
```
