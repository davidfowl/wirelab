# Discarding an unused request body

[CVE-2022-22720](https://www.cve.org/CVERecord?id=CVE-2022-22720)
motivates a reuse rule. [RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3)
requires consuming the entire request body or closing the connection.
[§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) allows an error
response before closing on incomplete input. The obligation was already
present in the protocol. Our earlier [event proof](../lean/Ingress.lean)
could not demonstrate that an actual socket took the failure branch.

[The test](../tests/server/drain_checks.py) sends a POST to an unused route. The route
does not use the body. The C# and dialect handlers can stage the bytes
before dropping them. Blood skips retaining the unused payload. None
implements the original Apache discard machinery. This is a local
behavioral test of the shared obligation.

* After a complete fixed or chunked body, expect a 404 and then a 200
  with the exact health payload on the same connection.
* After an invalid chunk delimiter or malformed trailer, the only
  response is 400 with close. A queued health request must yield no reply.
* Cut the two valid bodies at each incomplete byte position after the
  head. Half-close the write side and read through EOF. Require a 400
  with close and an empty body. No application success or reuse is allowed.

[Originally](drain-before.log) C# closed silently in all 32 cases. Blood
and the rustc compatibility build returned 400 in all 32. Both meet
the RFC requirement. The direct targets now share a stricter local policy.
[All three](drain.log) reported 400 and closed on all 32 cuts per listener.
The [streaming experiment](../spec/STREAMING.md#every-cut) covers the
distinct case of a committed 200 and checks the C# exception filters.
These tests do not observe internal side effects or prove that all errors
cause closure.

Run `source env.sh`, `python -m tests.server.drain_checks`, `python evidence/control.py`
and `bash evidence/check-antt.sh` after building. The Lean control turns
a framing error into a settled body. AnTT drainFailed proves terminal
failure for any event suffix in its abstract model.
