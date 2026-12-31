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
measure its admission delay. The trial checks one reuse. It leaves
full capacity recovery, continuous traffic during origin shutdown,
durable effects and rollback between approved versions open.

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

Offline with Vigil built, check the archived summaries, deliberate
mistakes in proxy logs and the order of the recorded marks.

```sh
python3 -B -m unittest bench.soak.origin.test_reload
python3 -B -c 'from spec.vigil.check import edge_reload; edge_reload()'
vigil/bin/vigil mutants spec/vigil/edge_capacity.vigil
```
