[Production comparisons](../) / [Interoperability #8](https://github.com/davidfowl/wirelab/issues/8)

# Can an HTTP client wait for an acknowledgement during an upload?

**Yes, in all 12 direct exchanges.** [Go](main.go) and [Node](node.mjs)
each waited for the server to acknowledge one byte before sending the
second. Both clients then sent a GET on that same connection.

| RC4 server | Go 1.27.5 fixed | Go chunked | Node 24.22.3 fixed | Node chunked |
|---|---|---|---|---|
| C# on .NET 11.0.1 | Pass | Pass | Pass | Pass |
| Blood | Pass | Pass | Pass | Pass |
| Native Rattle | Pass | Pass | Pass | Pass |

On 30 December 2026 [harness 26a30af0](https://github.com/davidfowl/wirelab/tree/26a30af0bd14263b369676f8864bd35fc6361a78/comparison/duplex)
ran each case once on private Linux loopback. [Results](b0365fd0.json)
identify the [RC4 archives](../../evidence/server_build/b0365fd0/).
Both builds and reports in each ZIP were verified. Only the first Checks
program per server ran. The staged files still matched after the run.

## What must arrive before the client can continue?

The [duplex handler](../../spec/DUPLEX-RESPONSE.md) reads the first
byte and hands the remaining upload to the response producer. The
clients use their standard HTTP transports. Each checks four events.

1. **Continue.** Send the POST head for `/first`. Wait for `100 Continue`
   before writing `a`. Offer to receive trailers with `TE: trailers`
   and name TE in the Connection field.
2. **Acknowledgement.** Wait for HTTP/1.1 200 and the first response
   byte `a` before supplying `b`. If the application waits for the
   complete upload before flushing, neither side can progress.
3. **Completion.** The fixed request sends two bytes. The chunked
   request also sends `X-End: yes` as a trailer. The complete response
   must be `abend:0` or `abend:1` respectively, with the response
   trailer `X-Complete: yes`. The digit reports the number of request
   trailers observed by the handler. It cannot establish their values.
4. **Reuse.** Read the end of the response, then request `/next`.
   Require an empty HTTP/1.1 204. Go rejects a second dial and checks
   the connection assigned by the transport. Node compares socket
   objects before ending the GET. A replacement connection fails.

This is an application contract. HTTP/1.1 alone does not require an
acknowledgement after each byte. The [raw socket check](../../tests/library/duplex.py)
also holds back the last byte of a trailer section and pipelines the
next request. Here the clients decide how to frame bytes and wait for
the whole response before the GET. An intermediary can buffer either
direction. The nginx deployment path remains untested by these cases.

The [Vigil model](../../spec/vigil/duplex_ack.vigil) explores a two-byte
upload without timeouts or transport failures. Waiting to flush until
both bytes arrive gets stuck. Reusing after the second acknowledgement
can precede response completion. The model catches both mistakes.
The client observations are separate from the model.

## Repeat on another build

Use a trusted checkout containing the full candidate commit, Go, Node
and .NET 11. Follow the [archive instructions](../../evidence/server_build/#can-each-client-reuse-a-connection-to-each-server)
to set `archives` and `revision`. From the repository root run

```sh
source env.sh
unset BLOOD_CHECKS
python3 -B -m unittest comparison.duplex.test_run
python3 -B tools/netns.py python3 -B -m comparison.duplex.run \
  --archives "$archives" --revision "$revision" --output duplex.json
```

Use a new output file. The [driver](run.py) allows 15 seconds per
client and Go also sets a ten-second context deadline. These bound the
test. They say nothing about a production latency target. Keep partial
files. Require exit zero, all 12 complete rows in order and
`filesCheckedAfter` set to true. Compare the recorded hashes against
GitHub's artifact metadata.
