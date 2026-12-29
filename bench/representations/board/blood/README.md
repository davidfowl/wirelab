# Native Blood task board

[Issue #399](https://github.com/davidfowl/wirelab/issues/399) uses the
unchanged server as a control. From the repository root, with Blood
installed, build the app and the library together at
[c4cd58e9](https://github.com/davidfowl/wirelab/commit/c4cd58e95999fa740bac07f7a85496121369bca1).

```bash
source env.sh
out=$(mktemp -d)
bash bench/representations/board/blood/build.sh "$out"
```

The script extracts the full Blood workspace so lint sees all callers.
It prints the compiler version and the executable's SHA-256 digest.
Use `$out/apps PORT`. The control uses Linux x64 and Blood 0.0.19
(`5e13f0cd`, store vintage `c0ae8ad1`).

## Where each copy happens

A successful [PUT](../../../../examples/apps/blood/tasks.blood#L107-L114)
moves the completed bytes into the board. The board keeps the latest
version per key. Nine populated keys hold 9,216 logical payload bytes
at the 1,024-byte limit or 27 with three-byte values. This excludes
capacity, tags, map storage and in-flight requests and replies.

The [read path](../../../../examples/apps/blood/tasks.blood#L76-L87)
checks the tag under the board lock. A matching conditional read returns
304 before `push_bytes`. GET and HEAD both copy the entire value into the
reply under the lock. The writer suppresses the HEAD payload later.

For 3,600 checked requests, multiply the number of 200 GET and HEAD
responses by the value length. These are source-derived bytes copied
by that one call. Allocation, retained heap, RSS and bytes sent require
separate measurements. The 900 warmup requests add a quarter of each
count and are excluded below.

| PUT bytes | Reads per PUT | Body copies | Bytes copied |
| ---: | :--- | ---: | ---: |
| 1,024 | None | 0 | 0 |
| 1,024 | 1 GET | 1,800 | 1,843,200 |
| 1,024 | 2 GET | 2,400 | 2,457,600 |
| 1,024 | 8 GET | 3,200 | 3,276,800 |
| 3 | 8 GET | 3,200 | 9,600 |
| 1,024 chunked | 5 GET, 2 HEAD, 1 conditional 304 | 2,800 | 2,867,200 |

## Why keep this as a control?

The [boundary example](../../../../comparison/boundary/blood/main.blood#L96-L140)
shares an immutable snapshot under its lock and returns it through
`handle_shared`. The [board](../../../../examples/apps/blood/main.blood#L28-L39)
selects streaming input for every task path. Its [handler](../../../../src/blood/application.blood#L470-L484)
has no shared return value, and [dispatch](../../../../src/blood/application.blood#L837-L867)
skips `handle_shared` on that path.

Switching to buffered dispatch would change when the application can
inspect the request and limit the body. A separate experiment could
return a shared snapshot from the streaming handler while preserving
the [bounded reads and drain](../../../../examples/apps/blood/tasks.blood#L59-L74),
the atomic tag check and the server's release of the snapshot after the
reply. It would need to account for superseded values held by readers.
