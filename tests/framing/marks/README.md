# Do our servers find the end of each request at every cut?

[framing.vigil](../../../vigil/models/framing.vigil) sends two requests with bodies on one connection, in two pieces, cut at each of 112 places. [run.py](run.py) sends the same bytes with the same 5 ms pause to a small server built on each library's public API. It writes the scenario's marks, and `vigil judge` applies the scenario to them.

| Mark | Who writes it | When |
| --- | --- | --- |
| `sent` | Driver | Before the first piece |
| `handled` | Server | When the handler starts. The reply carries the time from the same `CLOCK_MONOTONIC`. |
| `answered` | Driver | When a whole reply has come that repeats that request's method, target and body |
| `left_over` | Driver | After a third request on the same connection. 0 if the handler saw it exactly, 1 if not. |

```sh
dotnet build tests/framing/marks/csharp -c Release
(cd tests/framing/marks/blood && blood build -o marks)
(cd src/rattle && bazel build :framing_marks)
tests/framing/marks/c17/build.sh
python3 -m tests.framing.marks.run spec/vigil/traces/framing.trace
vigil/bin/vigil judge vigil/models/framing.vigil spec/vigil/traces/framing.trace --unit ns
python3 -m tests.framing.marks.run spec/vigil/traces/framing_c17.trace c17
vigil/bin/vigil judge vigil/models/framing.vigil spec/vigil/traces/framing_c17.trace --unit ns
python3 evidence/check-framing-marks.py
```

## What the recorded runs show

C#, Blood, native Rattle and C17 hold at all 112 cuts. In the 60 cuts that leave the first request whole in the first piece, each server handled it before the second piece was sent.

| Control | Result |
| --- | --- |
| The driver swaps the two replies, once per server | Breaks `replies_in_request_order` |
| [A server that takes each body to be one byte short](../../../evidence/check-framing-marks.py), the scenario's own mutant, in C#, Blood, Rattle and C17 | Breaks `both_answered` and `nothing_left_in_the_buffer` at all 112 cuts |

The altered Rattle server is built with rustc and has no native verdict.

The [C17 server](c17/marks.c) was recorded separately, into [framing_c17.trace](../../../spec/vigil/traces/framing_c17.trace), at 55cfc4a7 with cc 13.3.0. It holds at all 112 cuts and answered the first request between the pieces in all 60 cuts that leave it whole. [build.sh](c17/build.sh) compiles the library from its sources at `-O2`, without the release hardening flags of `src/c/build.sh`.

**What it does not show.** This is one run of each cut on one machine, with two pieces and a `Content-Length` body. TCP may join two pieces that are sent 5 ms apart, though the 60 early replies show that it did not in those cuts. `judge` cannot ask the two properties that read the model's own variables. Comparing what each handler saw covers them here.

## Why 112 cuts and not 94?

The scenario's requests had no `Host` field. [RFC 9112 §3.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2) requires a server to answer such a request with 400, so no correct server could have met the scenario. Each request now has `host: a`, nine more bytes, and the modeled server checks for it. No property changed.
