# Which waiting replies make room?

## Expectation before measuring

The [listener policy](../../../spec/CONNECTIONS.md#what-if-the-client-reads-slowly)
ends the oldest waiting replies first when their combined charge exceeds
128 MiB. A reply contains a 6 MiB body and a small envelope. Exactly 21
such replies fit. Under RFC 9112 §§6.3 and 9.3.2 an incomplete fixed
length response cannot be followed by the pipelined reply. A surviving
peer must get the exact bytes and the next response in order.

Use the ordinary stores with one worker to order each admission.
Read each head, then get a full small response on a fresh connection
within one second before starting the next large GET. Limit the client
receive buffer so each large response must wait. With 23 parked replies
expect only peers one and two to be cut off. Require the original 21
to survive in a separate run with no excess. A disposable newest-first
selection should pass below capacity but fail on the first victim above
capacity. Keep the existing eight-worker checks and their thresholds.

A second series exercises the charge itself. At 22 clients, three
4 MiB replies then nineteen 6 MiB replies fit with room to spare.
Adding the twentieth 6 MiB reply requires removing **two** 4 MiB
replies. After one removal the bodies alone total 128 MiB and the
encoded envelopes put the sum above the limit. A count-only limit or
charging only the bodies would miss this distinction.
