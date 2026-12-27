# Can Blood reuse the 64 KiB response allocation?

## Expectation before measuring

The [boundary store](../../../../../comparison/boundary/blood/main.blood)
copies the selected value into a new response on each GET. Retain the
copy and the mutex scope. Try reusing just the empty byte array after the
response has finished. A per-visit array may help pipelined requests.
A client waiting for each response can park after each GET, leaving that
array behind. A worker can keep one empty array across clients without
retaining one per parked connection. At eight workers, allow at most
512 KiB of array capacity between jobs.

Expect the worker version to carry 64 KiB across connections, the visit
version to carry it only through pipelined calls and neither to retain
a larger allocation. Require the same body, length and order across PUT,
GET, HEAD, missing keys and shorter replacements (RFC 9112 §§6.3 and
9.3.2). Compare fresh, visit and worker on the identical native binary.
Expect any useful CPU saving at 64 KiB rather than 3 B. Keep the
[scale comparison band](../../../scale/#what-this-does-not-show).
A result within about 10% is inconclusive. These are short experiments,
with no change to deployed code, CPU targets, response limits or TCP.
