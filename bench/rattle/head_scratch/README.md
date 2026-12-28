# Can a Rattle worker reuse an output vector?

[RFC 9112 §2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines the ordered response bytes. [Section 9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires response order on a pipeline. Preserve status, Date, fields,
framing and body across partial writes and across worker visits.

Local rule for this disposable experiment on 69f3158d. Each ordinary
worker starts with an empty output vector. It may reclaim a vector
only after delivery succeeds. Clear the length first and retain at
most 512 bytes of capacity. A parked reply owns its complete envelope
and offset until another worker resumes delivery. Keep all existing
timeouts, accounting, field and section limits. Do not change the
store workload or the Date sampling rule.
