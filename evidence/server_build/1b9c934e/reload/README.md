[Server RC6](../) / [Operations #10](https://github.com/davidfowl/wirelab/issues/10)

# Does nginx still count old uploads after a reload?

**Yes, for this configuration.** With 55 uploads still on the old origin,
one upload reached the replacement. nginx refused the next GET locally.
After one old upload finished, a new GET reached the replacement while
the remaining 55 uploads were still open.

| RC6 application | Uploads per old nginx worker | Uploads on replacement | GET at capacity | GET after one release | Verified uploads |
|---|---:|---:|---|---|---:|
| [C#](dotnet.json) | 23 + 32 | 1 | Local 503 | 200 | 56 |
| [Blood](blood.json) | 25 + 30 | 1 | Local 503 | 200 | 56 |
| [Native Rattle](rattle.json) | 26 + 29 | 1 | Local 503 | 200 | 56 |

Each run used **two processes of the same build**. The nginx master
kept its listener, server name and shared limit zone. Only the upstream
port changed. Each generation had two workers. Both old workers entered
graceful shutdown and both replacements started before the last upload
began. Waiting for the old workers to exit at this point would leave
them waiting for the client to finish sending.

The [driver](../../../../bench/soak/origin/reload.py) sent one byte of
each two-byte POST. Before and after the 503 the old origin charged
110 bytes and the replacement charged two. After the first refund the
charges were 108 and two, unchanged across the successful GET. Both
processes recovered all 32 MiB of upload credit. Both old nginx workers
exited cleanly before we stopped the origins. All six origin processes
drained.

## What can be checked again?

The live run verified status, length, checksum and EOF for each upload.
It matched worker identity and upstream address across all 58 log rows
per language. The 503 had no upstream attempt. The saved summaries
omit raw logs, worker notices and wire bytes.

[Vigil](../../../../spec/vigil/edge_capacity.vigil) checks the order of
six observations. The driver infers one available place from outstanding
uploads and subtracts the new GET for the final mark. These numbers
describe the model. The driver cannot see nginx's internal counters or
measure its admission delay. This first trial checks one reuse.

## Can the outgoing origin stop with 55 uploads pending?

**Yes. All three replacements also admitted 56 simultaneous uploads
after the old processes exited.** The first trial waited until after
the uploads to request shutdown. In this second trial the driver
closed the old origin's control pipe while the clients still held
back the last byte of each two-byte body.

| RC6 application | Pending uploads per old nginx worker | Old uploads completed | First upload on replacement | Second wave on replacement |
|---|---:|---:|---:|---:|
| [C#](drain/dotnet.json) | 25 + 30 | 55/55 | 1/1 | 56/56 |
| [Blood](drain/blood.json) | 26 + 29 | 55/55 | 1/1 | 56/56 |
| [Native Rattle](drain/rattle.json) | 27 + 28 | 55/55 | 1/1 | 56/56 |

1. Before stop, the old process owned the listener and charged 110 bytes.
   The replacement charged two. Linux then showed no listener on the old
   port and **55 established connections**. nginx refused GET 57 locally.
2. One old upload finished. With 54 old connections still established,
   GET 58 reached the replacement and returned 200. Only then did the
   driver let the remaining uploads finish. Both old nginx workers and
   the outgoing origin exited successfully.
3. The driver held another 56 uploads at once. The replacement charged
   112 bytes. nginx refused GET 115 locally. All replies matched the
   expected status, length, checksum and EOF. The replacement returned
   to 32 MiB free credit and drained cleanly.

The `listener` pairs count listening and established sockets on the
outgoing port. The `null` entries in `free` mean the driver could no
longer query that process. [Vigil scenario 6](../../../../spec/vigil/edge_capacity.vigil)
checks the order of 12 observations and catches a trace that refills
before drain. The live run checked all 115 access log rows per server.
Only summary counts and marks survive in the records.

This tests one stop per language with two processes of the same build.
It leaves sustained traffic, durable application effects and rollback
between approved versions open. [RC4 and RC5](../#can-we-identify-the-load-app-before-a-timed-trial)
cannot supply equivalent load archives at these limits.

## Reproduce

On 31 December 2026 each command ran once on private Linux x86-64
loopback with CPUs 0 and 1, .NET 11.0.1 and nginx 1.31.12. Both roots
of the [load archives](../archives.csv) were verified. Both processes
used the first root. Program, template and nginx hashes matched before
and after. All three commands exited zero. The enclosing shell reported
1, also observed with an explicit zero exit alone. We kept the first
recordings and verified them offline.

Run from the repository root. Set `archives` to the directory containing
the three load ZIPs, `nginx` to the verified executable and `out` to
an empty directory. The temporary directory must allow execution.

```sh
set -eu
export DOTNET_PROCESSOR_COUNT=2
records=evidence/server_build/1b9c934e
revision=1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7
digest=$(awk '$2 == "peers/nginx/objs/nginx" {print $1}' "$records/interop/SHA256SUMS")
for language in dotnet blood rattle; do
  python3 -B tools/netns.py taskset -c 0,1 python3 -B -m evidence.server_build.edge \
    --reload --language "$language" --revision "$revision" --records "$records" \
    --nginx-digest "$digest" --nginx "$nginx" --archive "$archives/load-$language.zip" \
    --output "$out/$language.json"
done
```

For the [shutdown run](https://github.com/davidfowl/wirelab/tree/d06beb349e7f062fe72393d8ed747cc74a6f81e7/bench/soak/origin),
add `--drain` alongside `--reload` and choose a new empty output
directory. The same host settings and archives were used on 31 December
2026. Each language ran once and returned zero.

Offline with Vigil built, check the archived summaries, deliberate
mistakes in proxy logs and the order of the recorded marks.

```sh
python3 -B -m unittest bench.soak.origin.test_reload
python3 -B -c 'from spec.vigil.check import edge_reload; edge_reload()'
vigil/bin/vigil mutants spec/vigil/edge_capacity.vigil
```
