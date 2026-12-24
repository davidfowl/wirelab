# Response origination time

[RFC 9110 §6.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.1)
requires an origin with a clock to generate Date on 2xx, 3xx and 4xx.
It permits Date on 1xx and 5xx and forbids generation without a clock.
[§5.6.7](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.7)
requires senders to use IMF-fixdate. This project assumes a working UTC
wall clock for each origin. A monotonic timeout clock cannot supply Date.

## What the comparison sources changed

[Kestrel tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/DateHeaderValueManagerTests.cs#L22-L73)
separate formatting, reuse between heartbeats and refresh. [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_header_filter_module.c#L476-L481)
copies a cached value. Its [UTC conversion](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_times.c#L320-L359)
bounds the year at four digits and derives weekdays from Thursday at the
Unix epoch. These examples motivate independent obligations for syntax,
freshness and representable dates. See the [pinned checkouts](../evidence/sources.lock).

All three servers sample per final response. No application field can
override Date. Informational responses omit it. Successful CONNECT
includes Date before the blank line transferring ownership of the stream.

* [C#](../src/csharp/Server.cs) formats UTC with the invariant R format.
* [Blood](../src/blood/reply.blood) uses UTC calendar components and
  writes English names and two-digit time fields. It assumes a four-digit
  year in the wall clock.
* [Rattle](../src/rattle/src/date.rs) uses whole POSIX seconds from 1970 through
  9999. An out-of-range reading stops the response. A binary search locates
  January 1, then the month scan consumes whole months. The remaining
  zero-based offset becomes a one-based day. Time zone and locale settings
  never enter that calculation.

## Evidence and limits

[Calendar.lean](../lean/Calendar.lean) establishes the Gregorian year
length from counts of multiples of 4, 100 and 400. Thirteen binary splits
suffice to bracket each supported day. The month lengths sum to that
year length. The decoder recovers a day from the sum of preceding months
and any valid offset in its month. The clock theorem recomposes seconds
from whole days and the three time components. The proof uses natural
numbers. Clock reads, machine arithmetic, weekday and name tables, byte
formatting and the connection to compiled code remain outside the proof.

[Compatibility tests](../src/rattle/compat_tests.rs) compare all 2,932,897
calendar days with a forward enumeration, then sample complete strings
including the 2038 boundary. [Controls](../evidence/date-proof.log)
change a month boundary in Lean and remove the century exception in the
compatibility build. [Live tests](../tests/server/date_checks.py) record a local
interval around each response and compare the sole Date value with the
independent Python GMT formatter. The [run](../evidence/date-live.log)
covers eight responses on each server, including a second request after
a one-second delay. It assumes a stable local test clock. The compatibility
compiler supplied the Rattle executable. The [date validators](VALIDATORS.md) exercise three incoming HTTP-date formats on the origin.

From the project root, after building the direct targets, run

```sh
source env.sh
bash evidence/check-calendar.sh compat
rustc --edition=2024 -A dead_code --test src/rattle/compat_tests.rs -o src/rattle/tests
src/rattle/tests
python -m tests.server.date_checks
```
