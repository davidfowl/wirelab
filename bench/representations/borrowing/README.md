# Can Blood parse field lines in the receive buffer?

[Issue #301](https://github.com/davidfowl/wirelab/issues/301) ·
[C# buffered reads](../segments/) · [Rattle visitor trial](../storage/) ·
[Field classification](../classification/)

**Decision.** Keep both patches as experiments. For wide fields, borrowing
consistently saves temporary capacity and resident memory. The helper
makes ownership clearest, but does not clearly improve CPU on common
requests. Before changing the shared reader, compare that lifetime with
the [single-classification trial](../classification/blood/trial.patch)
and recheck the compiled proof connections. Neither patch changes
production code or the endpoint API.

Blood's [reader at 4a33f9f](https://github.com/davidfowl/wirelab/blob/4a33f9f/src/blood/server.blood#L11-L32)
has already assembled a contiguous line when the strict table accepts LF.
It copies that line to a separate buffer, consumes CRLF and the preceding
bytes, then parses the copy. A field parser needs a slice for the duration
of one call. The handler can keep selected values longer, so those values
still need independent storage.

Both disposable trials keep the public API and the endpoint declarations
unchanged. They reuse the exact line table, cap, partial-read cursor,
deadline and idle-slot checks. The private scanner leaves a complete line
in the receive buffer and reports its length excluding CRLF.
The request line still uses owned scratch for HTTP/1.0 normalization.
Chunk sizes and chunk terminators use the original copying interface.

* [Direct](direct.patch) returns a status and length. A deferred consume
  covers every exit from the field loop body, including a skipped legacy
  field. There is no additional field-dispatch function.
* [Helper](helper.patch) passes the length through an output parameter.
  A synchronous function handles one borrowed field without access to a
  transport. The caller consumes exactly that line before acting on the
  status. The caller retains the section budget and end-of-head checks.

This uses the same short lifetime as Kestrel's
[header slices](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpParser.cs#L261-L350).
Its [incomplete-header tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpParserTests.cs#L335-L374)
and [split CRLF handling](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpParser.cs#L603-L641)
informed our deterministic split check. Blood can append fragments before
lending a slice. WireLab still requires CRLF under its strict RFC 9112
§2.2 policy. This is source review only. We did not run Kestrel.

## What disappears

The [meter](meter.py) counts each push in a separate build and checks its
length against the request bytes. Every trial sees 10 workloads, each
with 2 connections of 64 exchanges. These [3,840 exchanges](meter.csv)
include the final Connection field separately. For a persistent request
both trials copy just the request line. The table counts bytes excluding
CRLF. The capacity column sums observed increases in the header and
trailer scratch buffers, including the request line.

| Workload | Field bytes copied before → trial | Scratch capacity added, B |
|---|---:|---:|
| Small GET | 17 → 0 | 64 → 64 |
| 32 ignored fields | 817 → 0 | 64 → 64 |
| Ignored 4 KiB value | 4,122 → 0 | 8,192 → 64 |
| Selected 4 KiB value | 4,139 → 0 | 8,192 → 64 |
| Fixed echo, two selected fields | 58 → 0 | 64 → 64 |
| Chunked echo with trailer | 93 → 0 | 128 → 64 |

These counters exclude body staging, chunk scratch, owned application
fields and the receive buffer itself. They measure neither allocator calls
nor resident pages.

## Do the savings reach the handler?

The [socket comparison](run.py) used fresh processes in a balanced
rotation of Before, a second copy of Before, Direct and Helper. Each
occupied each position twice. Every response had to match the warm-up
and all other builds, including the body, framing, ordered fields,
trailer observation and final close. The [first pass](serial.csv) timed
4,096 exchanges per process after 1,024 warm-ups. The [repeat](repeat.csv)
timed 12,288. The mixed case uses two clients cycling eight workloads,
including empty and repeated selections, uploads and a 4 KiB field.

For each round the baseline is the mean of the two identical builds.
Changes are the median of eight ratios to that mean. Gap is the median
absolute difference between the identical builds divided by their mean.
Compare each change to that gap. The RSS numbers are medians in KiB,
measured after the last response with the process still running.

| Longer run | Baseline CPU µs | Gap | Direct CPU | Helper CPU | End RSS before / direct / helper |
|---|---:|---:|---:|---:|---:|
| Ignored 4 KiB | 36.79 | 3.2% | +2.0% | −0.3% | 2,388 / 2,332 / 2,328 |
| Selected 4 KiB | 39.21 | 3.6% | 0.0% | −0.3% | 2,496 / 2,380 / 2,376 |
| 32 ignored fields | 31.93 | 10.1% | −5.5% | −0.9% | 2,320 / 2,328 / 2,324 |
| Mixed | 34.89 | 5.1% | −0.8% | +3.2% | 2,506 / 2,436 / 2,428 |

On both 4 KiB cases and the mix, both trials used less end RSS than
either baseline in all eight rounds of both runs. Mixed median p99 was
614 / 587 / 598 µs on the repeat. The baseline p99 gap was 31%.
The initial ignored-wide CPU changes of −4.2% and −2.1% disappeared in
the longer run. No broad socket CPU or latency improvement follows.

A [longer control](controls.csv) repeated the small, fixed and chunked
cases because Direct cost 4.9% more CPU on the first fixed echo and
p99 rose 17.9%. The fixed change narrowed to +2.3% CPU and +7.9% p99,
against gaps of 2.3% and 10.9%. Helper cost +0.6% CPU on both small
and fixed, and −1.8% on chunked. Both trials added a few KiB of RSS
on these controls. The fixed control kept its 64-byte scratch capacity.

The [pipeline](pipeline.csv) sent groups of 16 requests, 8,192 exchanges
per process. With 32 ignored fields the CPU changes were −5.1% and
−2.7% against a 4.3% gap. With four long names they were −5.0% and
−7.0% against a 4.9% gap. In the [two-write case](split.csv) the client
sent those names across a write boundary. CPU moved −6.2% and −9.2%
against a 9.7% gap. The OS may coalesce writes. The native split test
below controls the actual read boundary.

## What the compiler did

The [native release builds](codegen.csv) used Blood 0.0.19 with symbols.
The original read_fields occupied 4,572 bytes and had three static
calls to bounded_line. Both trials replaced the third call with one to
scan_line. Direct grew read_fields to 5,867 bytes. Helper shrank it to
2,076 bytes but emitted 7,933 bytes for handle_field, with no separate
parse_field symbol. The executable's size-reported text grew by 2,873
and 1,012 bytes respectively. Static sites are distinct from calls per
request.

The [component driver](component.py) builds the real reader at release
optimization in a disposable Wire program. The Blood benchmark runner
does not grant host services to a benchmark function, so the program
provides them in main. Each iteration refills a reusable buffer, creates
a request, parses a complete head with an invalid descriptor that needs
no reads, and checks the selected count and unconsumed successor prefix.
The driver counts user and system CPU for the [entire subprocess](heads.csv),
including startup. There are 10,000 to 120,000 heads per subprocess.

| Input | Baseline ns/head | Gap | Direct CPU | Helper CPU |
|---|---:|---:|---:|---:|
| Small | 575 | 8.4% | −1.8% | +3.8% |
| 32 ignored | 7,131 | 6.5% | −6.4% | −3.9% |
| Ignored 4 KiB | 10,246 | 3.8% | −7.0% | +5.2% |
| Selected 4 KiB | 11,192 | 4.6% | −7.6% | −1.7% |
| Two selected | 1,147 | 2.2% | −4.5% | −1.1% |

## What was checked

* [The native test](checks.blood) supplies a scripted receive for five
  cuts within the name, value, field CRLF, 4 KiB ignored value and final
  CRLF, plus the fully buffered case. It observes two selected values
  and the authority after consuming a fixed body, parsing the next GET
  with another projection and reusing the buffer. All six schedules
  passed on each release build.
* [The existing checks](verify.py) passed on all three builds, including
  the 14 representation tests, public consumers, 95 refused and 31
  accepted framing examples, 30 early refusals, 17 double faults, four
  unfinished heads, HTTP/1.0, 130 public requests and the target tests.
  The matched benchmarks also passed the five-request pipeline and
  specialized endpoint checks before timing.
* No production code changed. This does not establish a proof for a
  different scanner or link the existing Blood IR proofs to the trials.
  The full multi-language suite was not run for these disposable builds.

## Reproduce

Run from the repository root on Linux x86-64 with the reader from
`4a33f9f`. The patches are local to temporary copies. The measured
machine was a Xeon Platinum 8573C. Compiler work continued on other CPUs.
Adjust the CPU numbers for the machine. The network namespace launcher
was unavailable here. We used dedicated loopback ports with no other
users of the same ports. Run the network commands serially.

```sh
source env.sh
m=bench.representations.borrowing
out="$PWD/../scratch/borrow-run"
python -B -m "$m.build" . "$out" before direct helper
python -B -m "$m.checks" . before direct helper
python -B -m "$m.verify" before direct helper
python -B -m "$m.meter" "$out" before direct helper --build .
python -B -m "$m.meter" "$out" before direct helper > "$out/meter.csv"
python -B -m "$m.codegen" "$out" > "$out/codegen.csv"
python -B -m "$m.component" "$out" --build before direct helper
taskset -c 2 python -B -m "$m.component" "$out" > "$out/heads.csv"
for trial in before direct helper; do
    python -B -m bench.representations.specialize.check "$out/$trial" blood
    python -B -c "from pathlib import Path; from bench.representations.paths.check import check; check(Path('$out/$trial'), 'blood')"
done
sync "$out"/{before,direct,helper}/blood
for mode in serial pipeline split repeat controls; do
    rounds=64
    if test "$mode" = pipeline; then rounds=128; fi
    if test "$mode" = repeat || test "$mode" = controls; then rounds=192; fi
    taskset -c 3 python -B -m "$m.run" "$out" "$mode" --server-cpu 4 --rounds "$rounds" > "$out/$mode.csv"
done
python -B -m "$m.report" "$out"
python -B -m "$m.report"
```

The last command alone replays the checked-in results. The final count
on each socket row is the number of rounds where the trial cost less
than both baseline processes.
