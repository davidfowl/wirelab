# Who owns the body reservation when a worker moves on?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous memory results](../interval/)

## Expected behavior before capture

Use the [buffered body policy](../../../../../../../../spec/CONNECTIONS.md#L754-L760).
RFC 9110 §10.1.1 requires a decision for an applicable Continue
expectation. WireLab chooses which bytes to charge and when to refuse.
RFC 9112 §9.3 requires consuming a request body or closing before reuse.

Start with 4,259,840 bytes. Reserve 65,536 for a fixed upload and the
whole 4,194,304 per-request limit for a chunked upload. Wait for one
100 Continue on each socket before sending any body. Leave both partial.
A bodyless GET must report zero free. A new one-byte upload must get
503 with zero length and close before any 100. Further body fragments
must leave zero free. Neither waiting request may release or reacquire
its credit when a worker returns to the listener.

Complete the uploads in each order. Require a 200 with the exact decoded
length and checksum. Follow each body on the same connection with a GET
for the available budget. Expect only the first charge back, then the
full capacity. Check successful drain. Use four workers for the common
case and repeat on one native Rattle worker with multiple connection
slots. The independent GETs must make progress while both uploads wait.
Keep the existing two-second adapter body deadline. No sustained run or
forced memory reclamation.
