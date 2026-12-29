[Production comparison](../README.md) / **Reverse proxies**

# Does a proxy agree with us about where a request ends?

A proxy sends requests from many clients over one connection to the server. If the two disagree about where one request ends, the bytes left over become the start of somebody else's request. That is request smuggling.

We put four proxies in front of the C#, Blood and Rattle servers. A small relay in between forwards bytes unchanged and counts connections. Every proxy adds one field to each request it forwards. If a handler sees a request without that field, the server has read content as a request.

| Proxy | Version | 33 ordinary requests used |
| --- | --- | ---: |
| nginx | 1.31.12, built from the [pinned revision](https://github.com/nginx/nginx/tree/52f869bc2629281372a8cf5756881d467afec23b) | 1 connection |
| HAProxy | 2.8.30, Ubuntu package | 1 connection |
| Apache httpd | 2.4.58, Ubuntu package, older than the pinned source | 3 connections |
| Go `httputil.ReverseProxy` | 1.27.5 | 1 connection |

Reuse matters. Without it a leftover byte harms nobody, and the test would pass for the wrong reason. nginx's own tests [number the connections](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/proxy_keepalive.t#L94-L163) for the same reason.

## Ordinary requests

Sixteen kinds, sent twice, plus one upload that waits for `100 Continue`. Uploads of up to 70 KB with a length or in chunks, content that looks like a request, and fixed, streamed and empty replies all arrived as sent.

There was one difference. nginx, Apache and Go dropped the trailer after a chunked upload, and HAProxy forwarded it. The content was intact. Our servers accept trailers when they connect directly, so this is the proxy's choice. Do not rely on request trailers behind a proxy without checking it.

## Hidden requests

37 requests with conflicting lengths, damaged chunks, odd spelling or odd line endings, each carrying `GET /hidden` in its content. After each one, three new clients ask for something else.

| | nginx | HAProxy | Apache | Go |
| --- | ---: | ---: | ---: | ---: |
| Refused or not forwarded | 29 | 26 | 24 | 23 |
| Forwarded to our handler as one request | 8 | 11 | 13 | 10 |
| Split by the proxy into two requests | 0 | 0 | 0 | 4 |
| Hidden request reached a handler unseen by the proxy | 0 | 0 | 0 | 0 |
| Another client got the wrong reply | 0 | 0 | 0 | 0 |

C#, Blood and Rattle gave the same result in every case. [All rows](results.csv), run at [3d50286b](https://github.com/davidfowl/wirelab/commit/3d50286b) with the native Rattle build.

**What does split mean?** Go read a request with both a length and `chunked` as chunked, so it ended early. It then treated the hidden text as the same client's next request, added its field and sent it to us. Go and our server agreed on both requests, so nobody else was affected. But the hidden request did run. If another proxy in front of Go checks access, it may never have seen it.

**Correction.** This page first said that no hidden request reached a handler. That was wrong. The driver ignored requests that carried the proxy's field, and it hung up as soon as the first reply arrived. One case is also left out for now while we check how one proxy handled it. Our servers refused that request and closed the connection.

**And without a proxy?** These proxies refuse or rewrite most of the 37, so our servers rarely saw the original bytes. We sent them directly too. All three servers refused 30 and closed the connection. They read the other seven as one complete request, with the hidden one inside its content.

**Could it fail?** We changed all three servers to ignore the declared length of a GET. The hidden request then reached the handler [behind all four proxies](../../evidence/check-proxies.py). None of the other 36 cases noticed that change.

## Interruptions and many clients

Clients leave, handlers fail, and idle connections close at a bad moment. When a proxy shares its connections, one client's failure can reach the next. We interrupted [requests on purpose](interrupt.py) in all twelve pairs. [All rows](interrupted.csv).

| What we did | What happened |
| --- | --- |
| Left partway through 20 uploads | No handler got one as complete |
| Made a handler fail partway through 20 replies | No client saw a complete reply |
| Left 160 large replies early | Later clients got their own replies |
| Sent 10 uploads over the limit | Each client got a 413, and no handler ran |
| Sent 60 POSTs just as the idle connection closed | None ran twice. Two or three failed in each C# pair, none in Blood and one in Rattle. An older run lost some in every Blood pair too |
| Ran 16 clients for six seconds, with hidden requests, cut uploads and abandoned replies mixed in | All 27,984 ordinary requests got their own reply and ran once |

**Why do some POSTs fail?** The proxy sends a request at the moment our server closes the idle connection. The proxy cannot know if the POST ran, so it reports an error and does not send it again. nginx [tests for this](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/proxy_non_idempotent.t#L88-L111). We aimed for that moment, with a 300 ms idle limit. To avoid it, set the proxy to drop idle connections before our `HeaderTimeout` or `header_timeout_ms`, which is 10 seconds by default.

**What did it find?** Refused uploads used to lose their 413, because our servers [stopped reading too early](../../spec/TEARDOWN.md#why-is-there-no-byte-limit). That is fixed, and all three now deliver it behind every proxy ([#51](https://github.com/davidfowl/wirelab/issues/51)).

**Could it fail?** We changed all three servers to accept a cut upload as complete. HAProxy, Apache and Go exposed it every time. nginx did not always, so do not rely on nginx alone for this. We also made a failed reply end as if it had succeeded. That was caught behind all four.

The altered Rattle servers are built with rustc and carry no native verdict. The altered Blood server had stopped working as a test: Blood now collects an upload in another place, and the old change no longer reached it. Nobody noticed, because `verify.sh` does not run these checks. It needs the proxies installed.

We changed one limit after the first run. It said that no hidden request may run. It now says that no request may run unless the proxy sent it, because Go splits some of them as described above.

## And our own proxies?

The C#, Blood and Rattle libraries can [forward requests](../../spec/PROXY.md) too. We sent the same requests through each of them, in front of our three servers, of Go and Kestrel, and of nginx, HAProxy and Apache with our C# server behind. That makes 24 pairs. [All rows](ours.csv).

| | Every pair |
| --- | ---: |
| Refused or not forwarded | 32 of 37 |
| Forwarded as one request | 5 of 37 |
| Split into two requests, unseen by the proxy, or a wrong reply for another client | 0 |

They refuse more than the four above. Two ordinary requests also differ: a chunk extension gets 400, and a trailer is dropped. Shared connections were used again in every pair.

The interruptions above held in all nine pairs with our own servers. [All rows](ours-interrupted.csv). Bad replies are in [proxy.py](../../tests/library/proxy.py), where the origin sends them byte for byte.

**Could it fail?** We made each proxy ignore the length of a GET, and end a cut reply as if it were whole. [Both were noticed](../../evidence/check-our-proxies.py) in all three.

**What this does not show.** Each proxy ran with one configuration, over loopback. HTTP/2, TLS, caching, Upgrade and CONNECT were not used.

```sh
source env.sh
apt-get install haproxy apache2-bin   # And nginx, or pass --nginx with your own build.
dotnet build comparison/proxies/csharp -c Release
(cd comparison/proxies/blood && blood build -o proxied)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :proxied)
cmp src/rattle/bazel-bin/proxied.verdict src/rattle/bazel-bin/proxied
python -m comparison.proxies.run --nginx /path/to/nginx
python -m comparison.proxies.interrupt --nginx /path/to/nginx
# Our own proxies
dotnet build comparison/proxies/kestrel -c Release
dotnet build tests/library/csharp -c Release
(cd tests/library/blood && blood build -o checks)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python -m comparison.proxies.run --ours --csv ours.csv --nginx /path/to/nginx
python -m comparison.proxies.interrupt --ours --csv ours-interrupted.csv
python evidence/check-our-proxies.py
python evidence/check-proxies.py --nginx /path/to/nginx
```
