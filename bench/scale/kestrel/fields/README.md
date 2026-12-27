# Which C# API should a header-selective GET use?

## Expected behavior before timing

For GET /stored-body on this fixture only, return a three-byte body
selected by the initial X-Field-24 lines. Field names compare without
case (RFC 9110 §5.1). Keep every occurrence in order (§5.3) and keep
case in the values (§5.5). A missing field, one value and two ordered
values select different arrays. Other fields may be omitted from the
handler view. The parser still checks all fields. Keep Host, response
framing (RFC 9112 §6.3), Date, body and same-socket persistence through
the announced close. Do not pool objects retained by an application.

Compare the default listener, projection alone, the same projection
on a registered endpoint, and a synchronous borrowed endpoint on
the same routes. Compare terminal Kestrel in the same host. Run five
rotations of both copies of all five modes for the short and 50-field
requests. For each step require at least 10% lower server CPU than the
faster control, beyond the duplicate control spread, in all five rounds
to call a CPU improvement. Report allocation separately and preserve
the small case, p99, client scheduling and identical-build reversals.
