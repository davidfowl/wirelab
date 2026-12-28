# How much can the comparison store prepare on PUT?

[Issue #378](https://github.com/davidfowl/wirelab/issues/378) · [Native AOT measurements](../budget26/) · [Application edit](edit.py) · [Checks on both servers](control.py)

The [store](https://github.com/davidfowl/wirelab/blob/1e3bb3f810a590e56a7f402f197520c4536a6214/comparison/boundary/csharp/Program.cs)
looks up the complete target on every GET and HEAD. It needs just one
initial header and serves a value until the next PUT. In private builds
we combine three changes using existing public APIs.

1. Register `HeaderProjection.Select("if-none-match")` with
   `ListenProjectedAsync` once. The [parser](https://github.com/davidfowl/wirelab/blob/1e3bb3f810a590e56a7f402f197520c4536a6214/src/csharp/Server.cs#L275-L298)
   still checks each line and handles protocol fields. A request with
   just Host no longer needs an array to deliver that field to the handler.
2. Search `request.Values("if-none-match")` with a struct enumerator.
   The comparison fixture checks for a literal wildcard on an existing
   key. This preserves the fixture's limited semantics. It does not
   implement general entity tag matching. PUT trailers remain separate.
3. Keep the PUT body copy. Store `new HttpResponse(200, request.Body.ToArray())`
   in the concurrent dictionary. Publish only the completed response.
   A successful unconditional GET or HEAD reuses it. A replacement
   installs a different response and array, leaving readers of the old
   value their snapshot.

The value is application-owned. The handler **never mutates** a published
response, its bytes or its lists. This is essential because `HttpResponse`
exposes mutable lists. The [writer](https://github.com/davidfowl/wirelab/blob/1e3bb3f810a590e56a7f402f197520c4536a6214/src/csharp/Application.cs#L463-L520)
still serializes each reply, including connection-specific framing.
The store retains one extra object per key and allocates that object
on every PUT, even if nobody reads the value. High key counts or frequent
writes could erase the benefit. The benchmark uses a read-heavy workload.
A timing difference includes all three changes. The [earlier JIT study](../../../scale/store_projection/)
tested field selection alone and found substantial CPU variation.

## Check a build

Use the [budget experiment build](../budget26/build.sh) from the repository
root in an empty private directory. Both compiled applications use the same
Http11 library. Run the ordinary binaries without instrumentation.

```sh
set -eu
out=$(mktemp -d)
for variant in stock projected; do
  bash bench/deployment/footprint/budget26/build.sh "$out" "$variant"
done
python -B tools/netns.py python -B -m bench.deployment.footprint.projected_store.control \
  "$out/stock-ordinary/app/Store" "$out/projected-ordinary/app/Store"
```

Both Native AOT binaries passed on Linux x64 with .NET 11.0.1.
The host denied network namespaces, so the run held the shared timing
lock and the interop lock on port 28738. The executable SHA-256 prefixes
were `1df04301d21a` and `15c3a1dbe09a`. Both compiler inputs named
`Http11.dll` had SHA-256 prefix `af06b53401f8`.

The checks cover fixed and chunked PUTs, trailers, Continue, replacement,
12 length boundaries, HEAD, 205, repeated Link fields, conditional requests,
misses and subsequent responses on a reused connection. Two readers
received the headers of a 1 MiB value before a third connection replaced
it. Both readers obtained the exact original bytes, missed a different
query and then read the replacement. Bytes could have been queued in
the kernel before the update. The check establishes the observed response
order without claiming a particular interleaving inside the server.
