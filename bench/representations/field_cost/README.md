# Should Blood combine field classification and borrowing?

[Experiment #302](https://github.com/davidfowl/wirelab/issues/302) compares
two independent decisions. How often do we recognize the same name?
How long do its bytes need to live? Keep the production reader for now.
Classification does most of the CPU work on field-heavy requests.
Borrowing saves scratch space, yet combining the changes gives back
some of the CPU gains on long names. The classified parser also needs
a new connection to the existing trailer proof.

## What each build does

| Build | Protocol decision | Line storage |
|---|---|---|
| before | Existing checks on the line | Copy into scratch |
| [classified](../classification/blood/trial.patch) | Pass a private tag and two slices | Copy into scratch |
| [helper](../borrowing/helper.patch) | Existing checks on the line | Borrow from the receive buffer |
| [both](combined.patch) | Same tag and slices as classified | Borrow from the receive buffer |

Apply the last patch **after** classification. In both, the synchronous
`handle_field` accepts one slice, splits it once and calls `parse_parts`.
The tag covers protocol rules even when the endpoint asks for nothing.
The caller still owns the byte budget and consumes exactly the complete
line, including an ignored HTTP/1.0 field. The request line keeps its
scratch for HTTP/1.0 normalization. Selected values and authority retain
their existing ownership. No endpoint, transport or public type changes.

The [pinned Kestrel reader](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpParser.cs#L261-L350)
uses short-lived slices. Its [incomplete header tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/HttpParserTests.cs#L335-L374)
informed the split checks in [#301](../borrowing/). This is source review.
The measurements and executed tests cover WireLab only.

## Where the combination wins and loses

Median CPU in microseconds per operation. The last two columns show the
median within-round change for both against each indicated build. The
number in parentheses counts rounds with lower cost out of eight.
A median of ratios can differ from a ratio of medians.

| Workload | Before | Classified | Helper | Both | vs before | vs classified |
|---|---:|---:|---:|---:|---:|---:|
| Buffered head, 32 ignored fields | 6.24 | 5.10 | 6.16 | 4.32 | −32.4% (8) | −13.4% (8) |
| Buffered head, two selected values | 0.84 | 0.81 | 0.89 | 0.66 | −20.7% (8) | −8.5% (7) |
| Pipeline, 32 ignored fields | 16.75 | 14.26 | 16.18 | 13.71 | −17.4% (8) | −3.2% (6) |
| Pipeline, four long names | 45.59 | 29.83 | 44.66 | 37.98 | −16.9% (7) | +26.7% (0) |
| Two sends, four long names | 52.22 | 38.08 | 47.08 | 43.68 | −12.4% (7) | +13.1% (0) |
| Pipeline, small GET | 6.85 | 6.98 | 6.84 | 7.09 | +0.2% (4) | +1.7% (3) |

The [head probe](heads.csv) refills a contiguous buffer, parses the
head and checks the number of selected fields and the next request's
prefix. It includes child process startup amortized over 10,000 to
120,000 heads and excludes the handler and network. The 32-field win
shrinks on a real connection. Even pipeline p99 for that case falls
in just four rounds. For long names, classification alone cuts pipeline
p99 in all eight rounds, from a median 1,086 to 833 µs.

In the longer one-at-a-time comparison, the helper alone and both
reduce median end RSS from 2,496 to 2,376 KiB on a 4 KiB selected
field. Both use less CPU in all eight rounds, by 4.8% and 4.7%
respectively. The combination lowers p99 in seven rounds, from 257
to 230 µs by median. In the shorter run, the combination was slower
than the helper alone in six rounds. There is no clear case for
adding the tag to save memory.

On the longer mixed run, both together lower end RSS from 2,500 to
2,428 KiB in eight of eight rounds. CPU drops from 29.86 to 29.44 µs
and p99 from 384 to 363 µs by median, each lower in just five rounds.
Use [the duplicate baseline experiment](../borrowing/) to judge noise.
These server costs include connection reuse and the application. They
cannot establish the cause of the [scale gap](../../blood/syscalls/).

The longer small GET control costs 4.1% more CPU with both changes
(six of eight rounds higher), reversing a 0.3% saving on the short run.
Fixed echo changes by −1.6% and chunked echo by +1.0% in the longer
controls. Neither makes a strong case for changing the default.
Next isolate scratch reuse across small requests on one connection
without extending the lifetime of any field or changing classification.

## Storage and generated code

The separate [scratch meter](meter.csv) checked 5,120 exchanges,
including final close fields. Classification leaves every measured
copy and capacity count unchanged. Borrowing removes 817 bytes of field
copies for 32 ignored fields, with the same 64 B of scratch growth.
For one 4 KiB ignored or selected value it removes 4,122 or 4,139 bytes
and cuts scratch growth from 8,192 to 64 B per persistent exchange.
Chunked echo scratch goes from 128 to 64 B. Counts exclude CRLF,
payload staging, chunk framing, selected storage and the receive buffer.
Capacity growth measures neither allocator traffic nor retained bytes.

[Release machine code](codegen.csv) from GNU size, nm and objdump shows
`read_fields` shrinking from 4,572 to 2,034 bytes in both. It calls a
576-byte helper. The 5,068-byte `parse_parts` is still present. Total
text grows from 576,206 to 578,090 bytes, while classification alone
uses 574,411. Zero means no separate matching symbol or direct call
in the named caller. These sizes do not explain the long-name reversal.

[Before optimization](ir.csv), all four pass the existing select,
coding_step and line_step extraction. The unchanged [trailer extractor](../../../evidence/check-trailer-observation.py)
**rejects both classified builds**. It requires two `parse_field`
specializations with two normalization sites apiece. The new builds have
one wrapper with none and two `parse_parts` specializations with four
sites in total. Counts alone cannot establish the caller relationship.
Before adoption, check both server paths and the remaining client wrapper
through to normalization, keep the response collector checks and rerun
the altered-build controls and proofs. No gate was relaxed.

## Checks and reproduction

Native Blood 0.0.19, Linux x86-64, Xeon Platinum 8573C with four CPUs of
quota. Public baseline ca57899. The before and helper timing binaries
and their split and framing results come from #301 at 4a33f9f. Blood
sources and the consumer are identical through dfaa1b9. All four ran
the endpoint and five-request pipeline checks before these timings.
The two new builds also passed six scripted split and reuse schedules,
check, lint, 14 representation tests, consumers, framing edges, early
refusal, HTTP/1.0, 130 public requests and target checks. The full
multi-language suite was outside this benchmark-only comparison.

Across 4,718,592 timed exchanges, each socket row uses a fresh process, 1,024 warm-up requests, 64 requests
per connection and the same checked responses. Across eight rounds,
each build occupies each position twice. The first workload rotates.
[Serial](serial.csv) and [two sends](split.csv) use 4,096 exchanges.
Two sends split at the first extra field's colon and can coalesce.
[Pipelines](pipeline.csv) submit 16 at once for 8,192 exchanges and
measure each reply from batch submission. [Repeat](repeat.csv) and
[controls](controls.csv) use 12,288 exchanges. Mixed uses two concurrent
clients cycling eight workloads. CPU is server process time. RSS and
private dirty pages are end snapshots. p99 includes client scheduling.
Compiler work continued on other cores. Adjust CPU numbers locally
and reserve the loopback ports. Run network commands serially.

Replay the recorded data from the repository root with
`python -B -m unittest bench.representations.field_cost.test_report`
and `python -B -m bench.representations.field_cost.report`.
For fresh builds and measurements use the following commands.

```sh
source env.sh
m=bench.representations.field_cost
out="$PWD/../scratch/new-field"
python -B -m "$m.run" "$out" build
python -B -m "$m.run" "$out" split-check
python -B -m "$m.run" "$out" verify
python -B -m "$m.meter" "$out" --build .
python -B -m "$m.meter" "$out" > "$out/meter.csv"
python -B -m "$m.run" "$out" codegen > "$out/codegen.csv"
taskset -c 2 python -B -m "$m.run" "$out" heads > "$out/heads.csv"
for trial in before classified helper both; do
    python -B -m bench.representations.specialize.check "$out/$trial" blood
    python -B -c "from pathlib import Path; from bench.representations.paths.check import check; check(Path('$out/$trial'), 'blood')"
done
sync "$out"/{before,classified,helper,both}/blood
for mode in serial pipeline split repeat controls; do
    taskset -c 3 python -B -m "$m.run" "$out" "$mode" --server-cpu 4 > "$out/$mode.csv"
done
python -B -m "$m.report" "$out"
# This final diagnostic exits 1 on the two documented extraction failures.
python -B -m "$m.ir" > "$out/ir.csv"
```
