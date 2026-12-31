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
direction. The [nginx comparison](#what-changed-behind-nginx) checks one configuration.

## What changed behind nginx?

**All 12 POSTs returned 200. Only six exchanges passed.** On the same
day, [harness df3c9000](https://github.com/davidfowl/wirelab/tree/df3c90003c53468e793404af6efbf3672a883bec/comparison/duplex)
used the same clients and archives through a fresh nginx 1.31.12
worker per case. [The configuration](nginx.conf.in) uses HTTP/1.1,
turns off request and response buffering, disables upstream retries and
enables response trailers. The [record](nginx-b0365fd0.json) includes
the nginx and template hashes. The driver exited 1. No retries.

| What the client saw | Fixed length | Chunked with a request trailer |
|---|---:|---:|
| Continue and the first acknowledgement | 6/6 | 6/6 |
| Exact response body | 6/6 | 0/6 |
| Response trailer checked | 6/6 | Not reached |
| Same downstream connection and a 204 from the origin | 6/6 | Not attempted |

Each Go failure printed `complete: remaining body "bend:0", read error <nil>`
after the initial `a`. The handler reported zero request trailers where
one was expected. Each Node failure printed `complete wrong reply body`.
Node did not print the actual count. Both clients stopped at the body
check, before checking the response trailer or issuing the GET.
The [log check](proxy.py) also failed on the missing GET. It checks
the selected upstream address before recording the connection number,
request number, method, path, upstream status and downstream status.
The connection number identifies the client side of nginx only.

This agrees with the [previous proxy comparison](../proxies/#ordinary-requests).
[proxy_pass_trailers](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_pass_trailers)
controls trailers coming **from** the upstream. An application behind
this configuration cannot rely on a trailer reaching the origin.
[RFC 9110 §6.5](https://www.rfc-editor.org/rfc/rfc9110#section-6.5)
warns that intermediaries can discard trailers. Put required data in the
request body or choose a path that preserves it and demonstrate that
behavior. Keep the failed rows when qualifying the application.

## Can the client still use the connection?

**Yes in [six RC6 follow-ups](../../evidence/server_build/1b9c934e/interop/#did-the-next-get-work-after-the-wrong-count).**
When the complete response to the chunked upload is exactly `abend:0`,
the clients now record `request-trailers:0`. They still require
`X-Complete: yes` and an empty 204 on the original client connection.
The marks `response-trailer` and `reused` record those checks. The
client exits 1 even when both succeed. A read error or any other wrong
body stops the exchange before the GET.

For a new server, check the application result and the next exchange
separately. The count tells the application whether it received the
expected number of trailers. The next GET tests whether both ends
agree where the response ended. A proxy can open a new upstream
connection for that GET.

This comparison checks a routing choice on loopback. It does not
measure the four-vCPU, 512 MiB origin budget in [#9](https://github.com/davidfowl/wirelab/issues/9).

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

To check an intermediary, run the same command with
`--nginx "$nginx"` and a different output file. Set `nginx` to the
absolute path of the trusted local binary. Check the observer separately
with `python3 -B -m unittest comparison.duplex.test_proxy`.

Use a new output file. The [driver](run.py) allows 15 seconds per
client and Go also sets a ten-second context deadline. These bound the
test. They say nothing about a production latency target. Keep partial
files. Require exit zero, all 12 complete rows in order and
`filesCheckedAfter` set to true. Compare the recorded hashes against
GitHub's artifact metadata.

## Check the public echo examples

[RC6 results](../../evidence/server_build/1b9c934e/interop/#can-every-pair-reuse-the-connection-through-nginx)
cover the example servers' `/echo` route. The [driver](echo.py) uses the
same three archived client checks as the direct pairing run. Each sends
fixed-length and chunked uploads, first without and then with
`Expect: 100-continue`. The client checks the bytes and a final GET.
Those modes come from the client code. The access log records final
statuses and request order, without the original framing headers.

The [independent reader](buffered.py) uses a single TCP connection for
each sequence, once directly and once through nginx. It checks lengths,
binary content, a successor and clean EOF. In the Continue case it
withholds all five payload bytes until it reads the interim response.
These checks use a Python reader because the standalone buffered client
examples are outside the release ZIPs.

From the repository root, use the [RC6 archive layout](../../evidence/server_build/1b9c934e/interop/#repeat-the-comparison)
and the same nginx binary. Set `archives` to the directory containing
`dotnet.zip`, `blood.zip` and `rattle.zip`. The [original manifest](../../evidence/server_build/1b9c934e/archives.csv)
supplies their hashes. Use a new output path for a live comparison.

```sh
records=evidence/server_build/1b9c934e
revision=1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7
python3 -B -m unittest comparison.duplex.test_buffered comparison.duplex.test_echo comparison.duplex.test_proxy
python3 -B -m comparison.duplex.echo --records "$records" --revision "$revision" \
  --output "$records/interop/echo.json"

# Optional live comparison on isolated loopback
source env.sh
unset BLOOD_EXAMPLE RATTLE_EXAMPLE BLOOD_CHECKS
python3 -B tools/netns.py python3 -B -m comparison.duplex.echo \
  --records "$records" --revision "$revision" --archives "$archives" \
  --nginx "$nginx" --output echo.json
```

Offline replay checks the identities, all 21 ordered outcomes and each
logged attempt. Only a live run verifies the executable files before and
after the run and compares response bytes. Retain partial records on failure.
