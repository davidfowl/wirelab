# Can a worker reuse the bytes that held the last reply?

For #303 on the [counted listener](occupancy.md), preserve the exact
ordered replies on every connection (RFC 9112 §§6.3 and 9.3.2).
A parked write still owns the bytes it has not sent. No worker may
clear them, retain a reference or reuse them for another response.

The existing writer reuses its output buffer across requests within
a visit. Give that buffer to the worker across visits, with a hard
limit of 512 bytes of retained capacity at each return. Drop anything
larger. Clear even on errors and keep the cleanup and hosted paths
independent. No cache of content, headers, dates or handler results.
Expect fewer capacity increases on repeated small responses. Extra
capacity can change whether the encoder coalesces head and body.
Test both ownership outcomes. Keep every admission gate unchanged.
