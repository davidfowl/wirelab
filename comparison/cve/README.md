# What do nginx, Kestrel, Go and Node answer to our tests for published CVEs?

[Comparisons](../README.md) / **CVE tests** · [Every answer](results.csv) · [Security comparison](../../evidence/SECURITY-MATRIX.md)

**They hold up.** All four kept answering, and none served a request that the bytes do not contain. We are stricter with ambiguous input. That does not show that we are more secure.

The 130 requests come from [our own regression test](../../tests/library/cve_public.py) for 11 public records. Our three servers give the expected answer to all of them, because we wrote the test for them. For the others "expected" only means "like ours".

| Server | Same | Accepts what we refuse | Refuses with another status | Closes without a reply | Waits for more | Other |
|---|---:|---:|---:|---:|---:|---:|
| nginx | 75 | 30 | 21 | 2 | 0 | 2 |
| Kestrel | 75 | 35 | 6 | 6 | 2 | 6 |
| Go | 53 | 30 | 34 | 0 | 11 | 2 |
| Node | 103 | 17 | 2 | 0 | 0 | 8 |

nginx 1.31.12, Kestrel 11.0.1, Go 1.27.5 and Node 22.24.0, 27 December 2026. Three runs gave the same 520 answers. Where a server accepts what we refuse, the next request on the connection was still answered correctly.

## Why do they differ?

Every difference has a public explanation. Most are choices the RFC leaves open.

| Input | Who differs | Why |
|---|---|---|
| A bare LF ends a line in the head or the trailers | nginx, Kestrel and Go accept it | [RFC 9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2) allows it |
| CR CR LF ends a line | nginx accepts it | Its [public parser](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_parse.c#L1085-L1096) skips the extra CR |
| A folded field line | Go accepts it | [RFC 9112 §5.2](https://www.rfc-editor.org/rfc/rfc9112#section-5.2) allows it when the fold becomes a space |
| Chunk extensions | nginx and Go skip them. Node accepts most well-formed ones. Kestrel accepts them but [refuses an unpaired CR or LF](https://github.com/dotnet/aspnetcore/blob/v11.0.1/src/Servers/Kestrel/Core/src/Internal/Http/Http1ChunkedEncodingMessageBody.cs#L358-L409), the fix for CVE-2025-55315 | [RFC 9112 §7.1.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.1) says to ignore unknown ones. We refuse all |
| A transfer coding other than `chunked` | nginx and Go answer 501 where we answer 400. Kestrel and Node check only that the last coding is `chunked` | A choice of status, or of who decodes the rest |
| A stray CR and then nothing | Go, and Kestrel twice, wait for more input | We refuse at the first wrong byte |
| A broken body that the handler does not use | They answer 404 first. nginx, Go and Kestrel then close, and Node adds a 400 | We read the body before we answer, and send only the 400. The next request is not served, except that nginx does not mind a broken trailer |
| Input that ends in the middle of a body | nginx twice and Kestrel six times close without a reply | [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) allows an error reply and does not require one |
| Trailers | nginx discards them, so it also accepts odd ones. The size limits differ | Ours is a local limit |
| "A request hidden in an oversized trailer" | nginx, Kestrel and Node answer three times | With a larger limit the bytes are three valid requests |
| Both `Content-Length` and `chunked` | nginx and Node refuse. Kestrel answers and closes. Go answers and keeps the connection open | See below |

**One departs from the RFC.** [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1) says a server must close the connection after a request with both a length and `chunked`. [Go 1.27.5](https://github.com/golang/go/blob/go1.27.5/src/net/http/transfer.go#L713-L729) uses `chunked`, as the RFC asks, and does not close. [Later Go source](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer.go#L716-L731) does, and quotes the rule. We read that source and did not run it.

## Limits

- This is a comparison of answers and no search for new problems. Only the published inputs were sent.
- A few hundred answers on loopback cannot show that a server is safe. The records were chosen by hand.
- Left out: limits on time, chunk metadata and ranges, and the rules for clients and proxies. Those tests need our own limits or programs.
- Each server ran with a small program from [our conformance kit](../kit), which echoes a body and answers a GET.

## Run it

```sh
source env.sh
out=$(mktemp -d)
bash comparison/boundary/build-nginx.sh comparison/sources/nginx $out/ref
dotnet build comparison/kit/kestrel -c Release -o $out/kestrel
go build -o $out/go comparison/kit/go/adapter.go
python tools/netns.py python -m comparison.cve.run --nginx $out/ref/objs/nginx --kestrel $out/kestrel/Adapter.dll --go $out/go > $out/results.csv
diff comparison/cve/results.csv $out/results.csv
```

It takes 80 seconds, mostly waiting for servers that wait too.
