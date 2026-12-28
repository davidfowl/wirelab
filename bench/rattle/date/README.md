[Rattle experiments](../) · [The same question for C#](../../dotnet/date/) · [Issue #384](https://github.com/davidfowl/wirelab/issues/384)

# Should a Rattle worker remember the last Date?

**No. It should write the date directly.** Remembering it saved server
CPU. Writing the 29 bytes without a formatter saved the same, and there
is nothing to keep fresh.

## What did we compare?

Every reply needs a Date, [RFC 9110 §6.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.1).
Rattle built it with `format!`, twice: once for the date and once for the
line around it. All builds read the clock for every reply.

| Build | How it writes the date |
| --- | --- |
| `plain` | `format!`, as before |
| `again` | A copy of `plain`. The gap between the two is the noise |
| `cached` | [Each worker keeps](cache.patch) its last second and 29 bytes |
| `direct` | [Digits and names](../../../src/rattle/src/date.rs) go straight into the line. Nothing is kept |

## What did it cost?

Server CPU per GET, median of 24 rounds. Four clients sent requests one
at a time, or 16 at once on each connection.

| Requests | `plain` | `again` | `cached` | `direct` |
| --- | ---: | ---: | ---: | ---: |
| One at a time | 16.56 µs | 16.69 | 16.20 | 16.16 |
| 16 at once | 5.23 µs | 5.26 | 4.90 | 4.94 |

Within each round, `direct` used 2.7% less than `plain` one at a time
(lower in 19 of 24) and 6.3% less in batches (24 of 24). `cached` used
2.2% and 7.0% less. The two identical builds differed by 0.6% and 0.3%.

Before this run we chose the rule: ship `direct` if it beat both plain
builds in both shapes by more than their gap, and prefer the cache only
if it saved 2% more.

## What do these numbers not show?

- One machine with four CPUs, shared by the client and the server. No
  independent repeat.
- No comparison with Hyper, no latency and no memory.
- One small reply. A larger reply gains less.

## What about the other servers?

C# [formats into the reply](../../dotnet/date/) and found no gain from a
cache. Blood [appends the digits](../../../src/blood/reply.blood) to the
reply. Neither changed.

## How do we know the dates are right?

The [compatibility tests](../../../src/rattle/compat_tests.rs) check every
day to the year 9999, every second of a week, six known dates and the
first second out of range. Swapped weekdays, minutes taken from seconds,
a wrong tens digit and a missing carriage return each fail them. The old
and new code also agreed on 26,482,473 dates. The client above checks the
Date of every reply against the clock.

An [earlier branch](https://github.com/davidfowl/wirelab/tree/a2d44b89cb91fc4be946e0d5c821c32f3aa578b0/bench/rattle/date)
checked the cache itself, with models and a traced build.
`cache.patch` is that cache on the source just before this change, 44aba7d2.

## Run it

Build `:store` for each version as [verify.sh](../../../verify.sh) does.
Put the programs in one folder as `plain`, `again`, `cached` and
`direct`, then:

```bash
python3 -B -m bench.rattle.date.cpu FOLDER 24 cpu.csv
python3 -B -m bench.rattle.date.cpu bench/rattle/date/cpu.csv
```
