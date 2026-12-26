# One bounded request length in Blood

A handler still selects fields the same way. Framing needs the numeric
length even if the handler never reads that header. The reader checks each
digit of the trimmed value and accumulates while the previous count is at
most 16 MiB. After that, only syntax matters. This preserves 400 for a
non-digit after a large prefix and 413 for a valid excessive count. A
selected valid length keeps its original spelling. Refused values never
need a field allocation. Response metadata has its own rules.

This removes the separate length-list search from ordinary fields. The
first excess field still needs that check because the field-count gate
can end processing before the decimal reader runs. The buffered regression
checks 400 versus 431 there, plus the unread suffix, capture and leading
zeroes. The duplicate check, line and aggregate budgets, generic field
validation, trailer rules and body admission still apply. "One pass" here
means one pass over the digits for syntax and conversion. Reading the line
and validating its general grammar have their own costs.

We read Kestrel's [default byte path](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpRequestHeaders.cs#L94-L116)
and [header tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpRequestHeadersTests.cs#L697-L733).
Those informed the complete digit check and the separation of repeats
from conversion. We kept WireLab's own limit and status rules under
[RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6) and
[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3).
This was source review. We did not run those upstream tests.

## Where the change matters

- `before` and `copy` are fresh launches of the same 60c39a5 reader.
  `decimal` uses the earlier 9c1fef8 loop with the separate comma scan
  and capture before conversion. `trial` moves validation ahead of capture
  and drops that scan on ordinary lengths. Only request.blood and
  server.blood vary in the consumer. Main through 56ec516 had the same
  baseline reader.
- The buffered test refills an in-memory buffer, reads a complete head
  and checks the framing state, selected header and unread body and next
  request. It includes process startup amortized over 120,000 iterations
  (20,000 for the padded case). The meter counts child user and system CPU.
- In each of eight rounds the baseline is the mean of the two identical
  launches. We report the median of the paired percentage changes.
  The gap is the median absolute baseline difference divided by that
  round's mean. A win beats both controls in the same round. The orders
  rotate so each build occupies each position twice. Gaps describe noise,
  they are not confidence intervals.

| Buffered head | Trial CPU change | Recheck | Baseline gaps |
| --- | ---: | ---: | ---: |
| GET without length | +3.1% | −3.5% | 6.8%, 13.6% |
| Fixed 3, unselected | −7.0% | −2.9% | 9.8%, 5.3% |
| Fixed 3, selected | −2.6% | −2.0% | 3.2%, 11.7% |
| Zero | −6.5% | −5.8% | 5.7%, 9.2% |
| 1,023 leading zeroes then 3 | −35.2% | −35.4% | 0.4%, 3.7% |

For the padded case the medians were 8,494 to 5,519 ns and 7,724 to
5,183 ns. The trial won all 16 rounds. The earlier loop saved 24.7%
and 26.3%. The trial saved a further 12.3% and 12.6% against that loop.
The single-digit results are much closer to the control spread.

The [field allocation probe](alloc.py) uses Blood's benchmark counters
and verifies a checksum including the stored field count. Unselected 3
and padded 3 stayed at zero. Selected `003` kept its two allocations
and 296 bytes. Selected over-limit and malformed values each fell from
two allocations and 296 bytes to zero. This measures one field, excluding
other request objects and kernel memory.

## Socket measurements

Each launch warms up on 1,024 exchanges, then measures 64 or 192
connections with 64 exchanges each. The single-client POSTs echo three
bytes with two selected trace headers or use chunked framing and a
trailer. The padded case changes only the fixed length spelling.
Mixed uses two client threads across eight workloads including selected,
absent, repeated and 4 KiB fields. The driver checks the response, body,
Date, framing and close and compares signatures across builds.
Server CPU includes all its threads. Client p99 includes scheduling and
the first connection setup per batch of 64. Memory samples are end RSS
and private dirty pages, not peak or cumulative allocation.

| CPU per exchange | 4,096 | 12,288 | 12,288 recheck | 12,288 cores 1/2 | All 32 rounds | Control gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GET | −0.7% | +0.7% | −2.2% | +4.8% | −0.3% | 7.7% |
| Fixed | +0.8% | +4.2% | +2.6% | −1.2% | +0.8% | 4.6% |
| Chunked | −6.3% | +4.5% | +2.7% | −4.4% | +1.3% | 3.2% |
| Mixed | −5.4% | +2.4% | −2.2% | −0.2% | −1.5% | 5.1% |
| Padded | −16.0% | −13.3% | −3.8% | −10.4% | −10.7% | 7.4% |

The final two columns give every round equal weight. The last run moved
the client and server from CPUs 3/4 to 1/2 after the portable suite
finished. Across 6,553,600 measured exchanges the padded case beat both
controls in 23 of its 32 rounds. Its first long run went from 30.80 to
26.87 µs CPU and 283 to 247 µs p99. The next run saved just 3.8% CPU
against a 4.3% control gap. Padded end RSS went from 2,396 to 2,400 KiB
and private dirty from 1,232 to 1,228 KiB.

Keep the change for the repeatable reduction in buffered work on long
lengths and the eliminated refusal allocations. The fixed and chunked
increases on the first two long runs warrant watching. On the other
cores those increases reversed but the unchanged chunked controls
differed by 25.2%. Mixed p99 changed by −22.6%, +20.9%, −5.9% and
+4.8%. There is no reliable conclusion about normal traffic, RSS or tail
latency. Repeat with isolated physical cores before relying on a
single-digit difference.

## Generated loop and proof boundary

[codegen.csv](codegen.csv) records the optimized consumer. Total text grew
128 bytes. `read_fields` shrank by 25 bytes and `parse_field` grew by 99.
The x86-64 digit loop compares the low byte of `b - 58` with 246.
Two scaled address calculations compute the next decimal value. A
conditional move keeps it when the old count was below 16,777,217.
A long input still pays for those calculations after the cap.

[loop.py](loop.py) matches that instruction sequence, operands and back
edge and extracts constants. [Loop.lean](Loop.lean) checks one modeled
iteration for a loaded byte, equivalence to `Decimal.step` and the
accumulator bound, including arithmetic for discarded candidates.
Decrementing the extracted cutoff fails the proof. This trusts GNU objdump
and the handwritten instruction model. It does not prove the branch
destination outside the loop, initialization, memory reads, traversal,
status or the compiler. The matcher is deliberately build-specific.

## Reproduce

Linux x86-64, virtual Xeon Platinum 8573C with a four-CPU quota,
Blood 0.0.19 (5e13f0cd), repository Lean and GNU binutils. Use a full
clone with both comparison commits available. Run from the root with
the documented loopback isolation or exclusive ports. Adjust the CPU
numbers for the available affinity mask. Other host activity included
a pinned compiler bootstrap and, during some runs, the portable suite.

```sh
source env.sh
git fetch --no-tags origin wirelab-parse-once
out=$(mktemp -d)
mkdir "$out/recheck" "$out/quiet"
m=bench.representations.length.bounded
python -B -m "$m.build" "$out" consumer
python -B -m "$m.build" "$out" heads
taskset -c 3 python -B -m "$m.alloc" "$out" > "$out/alloc.csv"
taskset -c 4 python -B -m "$m.run" "$out" heads > "$out/heads.csv"
for build in before decimal trial; do
    taskset -c 3,4 python -B -m bench.representations.specialize.check "$out/$build" blood
    taskset -c 3,4 python -B -c "from pathlib import Path; from bench.representations.paths.check import check; check(Path('$out/$build'),'blood')"
done
sync "$out"/{before,decimal,trial}/blood
python -B -m "$m.run" "$out" codegen > "$out/codegen.csv"
python -B -m "$m.loop" "$out/trial/blood"
for mode in serial repeat; do
    taskset -c 3 python -B -m "$m.run" "$out" "$mode" --server-cpu 4 > "$out/$mode.csv"
done
taskset -c 2 python -B -m "$m.run" "$out" heads > "$out/recheck/heads.csv"
taskset -c 3 python -B -m "$m.run" "$out" repeat --server-cpu 4 > "$out/recheck/repeat.csv"
taskset -c 1 python -B -m "$m.run" "$out" repeat --server-cpu 2 > "$out/quiet/repeat.csv"
python -B -m "$m.report" "$out"
```

Replay the checked-in rows with `python -B -m bench.representations.length.bounded.report`.
Run the controls with `python -B -m unittest bench.representations.length.bounded.test_report`.
They check rotations, counts, response signatures, timing validity and
allocation behavior. Percentage changes are observations, never test
thresholds.
