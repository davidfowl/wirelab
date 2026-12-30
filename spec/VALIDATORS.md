# When does a date decide the response?

The test origin owns an immutable representation on /health and /status/304.
Its bytes are `ok\n`, its tag is `"ok,v1"` and its selected modification time is
**Tue, 29 Feb 2000 12:34:56 GMT**. GET and HEAD return Last-Modified on 200.
A 304 retains Date and ETag and omits content and Last-Modified. See
[§8.8.2](https://www.rfc-editor.org/rfc/rfc9110#section-8.8.2) and
[§15.4.5](https://www.rfc-editor.org/rfc/rfc9110#section-15.4.5).
The fixture assumes a working UTC clock later than the modification time.
Other routes have no known modification time. This avoids inventing a timestamp for
a dynamically generated response. A mutable store would have to obtain the tag,
modification time and bytes from a consistent snapshot.

## The ordered decision

After ordinary request checks, apply [§13.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-13.2.2)
in this order. Stop on the first terminal result. Field arrival order is immaterial.

| Condition | When evaluated | Terminal result |
|---|---|---|
| If-Match | Present | 412 on failure of the strong test |
| [If-Unmodified-Since](https://www.rfc-editor.org/rfc/rfc9110#section-13.1.4) | If-Match absent and modification known | 412 if modified later |
| If-None-Match | Present | Weak match gives 304 on GET or HEAD and 412 otherwise |
| [If-Modified-Since](https://www.rfc-editor.org/rfc/rfc9110#section-13.1.3) | If-None-Match absent, GET or HEAD and modification known | 304 if modified at or before the date |

For example, If-Match with the current strong tag suppresses yesterday's
If-Unmodified-Since. It still permits today's If-Modified-Since to produce 304.
A nonmatching If-None-Match suppresses that second date even though it passes.
Invalid dates, repeated date fields and lists of dates are ignored.
The origin rejects preconditions in trailers by local policy. A final early
response in place of 100 closes the connection. See [tag syntax](CONDITIONS.md).
[If-Range and byte selection](RANGES.md) follow a normal GET decision. Duplicate-success detection for writes remains open.

## A second changes the century

[§5.6.7](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.7) requires
IMF-fixdate output and acceptance of that syntax, RFC 850 and asctime input.
An RFC 850 date **more than** 50 years ahead rolls back a century.
Compare UTC month, day, hour, minute and second in order. Take the last year
with the requested final two digits no later than the resulting upper bound.
With the reference frozen at 1 March 2026 12:34:56 UTC, year 76 means 2076
at 12:34:56 on 1 March and 1976 at 12:34:57. Sunday and Monday respectively
provide independent observations of the selected year through weekday validation.

The three readers use exact case, fixed separators and Gregorian day checks.
Local limits are years 1900 through 9999, consistent weekday, and second 60 only
at 23:59 on a month's last day. The last rule checks shape only. No historical
leap-second list is consulted. A century is selected before validating the day.
For a leap-day anniversary in a non-leap year the comparison treats 28 February
as before the cutoff and 1 March as after it.

## Which part belongs to the library?

A handler receives field values. It may keep the representation's
modification time and apply the ordered decision above, or forward the
values to an origin that owns the representation. Preserve the two
spaces in `Sun Nov  6 08:49:37 1994`. The first separates the month
from the day and the second occupies the tens position. Replacing both
with one space changes the syntax.

The [public adapter check](../tests/library/proxy.py) compares each
value at the next origin, including both sides of the century cutoff.
[RC4 results](../evidence/server_build/b0365fd0/#do-the-original-dates-reach-the-application)
cover this path. To claim correct interpretation, also exercise the
application's parser and reference clock. A proxy can forward both
dates perfectly without knowing which century either one belongs to.

## What the comparison sources taught us

* [Go's format examples](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/header_test.go#L118-L139)
  and [file tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/fs_test.go#L910-L929)
  led to the same decision under each spelling and on either side of equality.
* [Apache's two presence checks](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/http/http_protocol.c#L602-L668)
  motivated crossing both pairs of fields. A single flag for any tag loses information.
* [nginx's fixed pivot](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_parse_time.c#L139-L146)
  prompted a moving-clock experiment. This is a policy comparison, with no CVE assigned here.
* [Kestrel's date manager tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/DateHeaderValueManagerTests.cs#L22-L73)
  concern the [response clock](DATE.md). Freezing the parser leaves that clock live.

## Evidence and assumptions

[DateGate](../lean/DateGate.lean) proves the ordered rule against a pair of
independent selections and proves the century window and maximality.
[DateGateIL](../lean/DateGateIL.lean) composes both compiled C# lookups.
[CenturyIL](../lean/CenturyIL.lean) symbolically executes one restricted
instruction sequence with bounded signed arithmetic. It assumes a valid
reference year, nonnegative packed suffixes below ten billion and two digits.
The extraction checks the static signature and the absence of exception handlers.
The changed branch leaves both lookup bodies intact. [AnTT](../antt/src/Lib.antt)
checks independent ordering properties. No proof here connects raw field bytes,
clock reads, caller arguments, calendar libraries or actual writes end to end.

The [wire oracle](../tests/server/validator_checks.py) exercises all three direct listeners.
The [clock experiment](../evidence/check-century.py) rebuilds isolated copies.
The [compatibility day test](../src/rattle/compat_tests.rs) enumerates all days from
1970 to 9999 at 12:34:56, comparing formatted and parsed results against a
forward counter. This is finite testing with rustc. Native Rattle remains open.
See [results](../evidence/validators.log). Reproduce from the project root with
`./verify.sh compat` or after a build with the following commands.

```sh
source env.sh
bash verification/prove.sh
bash evidence/check-antt.sh
python -m tests.server.validator_checks
python evidence/check-century.py compat
```
