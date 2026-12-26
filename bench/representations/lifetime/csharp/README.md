# A single header slot per C# connection

[Issue #304](https://github.com/davidfowl/wirelab/issues/304) compares
[6e6864e](https://github.com/davidfowl/wirelab/tree/6e6864e) with a
[disposable patch](trial.patch). Reuse pays for its extra reference on
the **second** borrowed request with exactly one selected field. Every
connection pays 8 B, including ones that never use the slot.

The [previous inline trial](../../storage/) grew both async state machines.
Here the Release sizes stay at 400 B for Session and 256 B for DispatchAsync.
The shallow Wire object grows from 232 to 240 B. Its first qualifying
request allocates the same 40 B array as before. The array stays on that
connection until it dies. Each later qualifying request saves 40 B.
The parser still owns and decodes the selected value.

Only the synchronous borrowed callback sees a span over this array.
The callback cannot retain the span. It can keep a copy of an HttpField
and its immutable strings. The writer clears the slot after the callback
before a write can suspend. The session finally block also clears it on
early exits and exceptions. Dispatch stays sequential. Repeated fields,
trailers and all retainable handlers keep their original ownership.

## Managed bytes per completed request

| Hosted POST | 1 request per connection, before → after | 64 requests, before → after |
|---|---:|---:|
| Absent | 608 → 616 | 237.875 → 238.000 |
| Empty | 648 → 656 | 277.875 → 238.625 |
| 16 bytes | 704 → 712 | 333.875 → 294.625 |
| 4,096 bytes | 8,864 → 8,872 | 8,493.875 → 8,454.625 |
| Two occurrences | 752 → 760 | 381.875 → 382.000 |
| Retained projected headers | 792 → 800 | 421.875 → 422.000 |
| General buffered handler | 1,080 → 1,088 | 520.875 → 521.000 |

The [probe](Probe.cs) runs 128 warmups and 1,024 measured requests per
case using the test transport. Each body is three bytes. The probe checks
every 204 response, reads borrowed values and rechecks all saved header
lists after the last request. Every operation must finish inline.
The calling thread's allocation counter includes connection setup and
processing. It excludes peer and route setup. Both [runs](allocations.csv)
agreed exactly in opposite build orders. Divide bytes by count for each
row. State rows measure managed value size. Wire rows measure 256 objects
without running constructors. None measures peak live memory or CPU.

## Replay

Run from the checkout root on Linux x64 with .NET SDK 11.0.101. The build
uses the [same consumer](../../specialize/Routes.cs), server GC and default
compiler async on both versions. The checks use those library DLLs with
tiering off, including the existing field-names and body-lifetime suites.
The new CSV is written only to a fresh output path.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
dir=bench/representations/lifetime/csharp
python -B "$dir/build.py" . "$out"
python -B "$dir/checks.py" . "$out"
```
