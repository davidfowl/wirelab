[RC9](../) · [Archive digests](../archives.csv) · [Private contract](../../../../bench/soak/origin/#private-origin-contract)

# Which messages can go through nginx?

**Pass the private C# origin interoperability decision.** Required
application data must travel in the message body. A 200 status by itself
can hide a missing request trailer.

| Check on the archived builds | Observed result |
|---|---|
| [Private route](../profile/) | 21 verified requests per copy on all six load builds, including a tagged GET after every upload |
| [Direct native pairs](../pairs.json) | 9/9 streamed echoes and 9/9 duplex trailer exchanges |
| [Echo through nginx](echo.json) | All nine pairs streamed four 262,171-byte messages per pair and verified the next GET. All 12 independent reader checks passed. |
| [Go and Node directly](direct.json) | 12/12 passed, including the next message on the connection |
| [Go and Node through nginx](nginx.json) | 6/12 passed. All six requests requiring a trailer failed. |
| [Seven stores](SHA256SUMS) | All 595 observations matched the expected policies. |

## What did a failed request look like?

Each Go and Node client sent a chunked POST requiring one request
trailer. On each server the handler saw **zero** request trailers.
The client received a 200 and the response trailer, then a 204 on the
same downstream connection. The observer failed the exchange and
exited 1. That mismatch matters for applications that need the field.
The [existing contract](../../../../bench/soak/origin/#private-origin-contract)
excludes that dependency. [RFC 9110 §6.5](https://www.rfc-editor.org/rfc/rfc9110#section-6.5)
allows trailers to be discarded. Keep [#8](https://github.com/davidfowl/wirelab/issues/8)
open for broader interoperability. The access log cannot establish
upstream reuse or who generated an interim response.

## What did the reference implementations do?

Each store ran 85 cases, including 16 eight-request histories from Lean
and four TLC offer pairs. Kestrel, Go, Node and nginx accepted the
tested chunk extension. C#, Blood and native Rattle returned 400 and
closed. A fresh GET on each of those three confirmed the key was absent.
The [policy differences](../../97696b55/results.md#can-these-clients-use-the-private-origin)
for response trailers also repeated.

Use the [comparison procedure](../../1b9c934e/interop/#repeat-the-comparison)
with the [18 inputs](SHA256SUMS), RC9 ZIPs and harness
[`d606ea66`](https://github.com/davidfowl/wirelab/tree/d606ea66).
The first copy per language ran on private Linux loopback on 31 December
2026 with .NET and ASP.NET Core 11.0.1, Go 1.27.5, Node 24.22.3 and
nginx 1.31.12. The store run used CPUs 3–4 and the duplex run CPUs 0–1.
After excluding the first three machine-specific path lines, all 139
lines of store output matched RC8. The SHA-256 was
`49efae1bdf656174b9446fcf12cb65c4e50ef30ac78c6aaa72b0503da03eddfd`.
