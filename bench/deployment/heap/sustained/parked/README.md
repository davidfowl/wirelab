# What does a connection keep while it waits?

**About 400 bytes less continuation storage per warmed connection** when
the server waits for input before entering the full request handler.
[Issue #296](https://github.com/davidfowl/wirelab/issues/296) stays open.
These are disposable .NET 11 JIT builds. The first batch cost more CPU
and the existing proof extractors reject the experimental layout.

**The lift is now in the server**, [measured again](../../../../csharp/continuations). The split is not. This page and its checks describe revision 7b391216. The shipping extractors have moved on, so replay [link.py](link.py) and the [proof](proof) at [61ffac65](https://github.com/davidfowl/wirelab/tree/61ffac65).

[What remains live in the shipping store?](live/) The 96-byte continuation
disappeared once per waiting peer. Array counts varied enough to reverse
the change in total managed bytes in one of two pairs.

## Move the wait in two steps

The [shipping listener](../) already returns pooled buffers when its
zero-byte read suspends. The runtime still needs enough state to resume
each caller. [build.py](build.py) changes only the copy of Server.cs in
each build. [link.py](link.py) checks the runtime async metadata for
Session, RequestLine and Fill in all three stores and both response
probes, plus ProcessRequest wherever present.

| Build | Where the first read suspends | Continuation bytes, runs 1 / 2 | All live bytes, runs 1 / 2 |
|---|---|---:|---:|
| stock | Session → RequestLine → Fill | 1,051,512 / 1,051,552 | 3,154,025 / 3,161,699 |
| lift | Session → Fill | 955,552 / 955,552 | 3,065,341 / 3,074,479 |
| split | Small Session → Fill, then call ProcessRequest when ready | 651,552 / 651,552 | 2,770,453 / 2,760,141 |

Each graph follows 20,000 checked GETs with 1,000 peers still open.
In both runs lifting the wait removed 1,000 continuations of 96 bytes.
Splitting the method replaced 1,000 objects of 448 bytes with 1,000 of
144 bytes. These are differences in the [size histograms](profiles.json).
The graph alone cannot name the method behind each object. The entire
managed graph shrank by 12.2% and 12.7%. Cancellation still accounted
for 496,096 bytes, socket objects 401,160 and Wire instances 232,000.

The diagnostic triggers a collection. In separate undiagnosed processes
median proportional set size after the first GET on each of 1,000
connections was 40.28, 39.64 and 39.90 MiB for stock, split and the
identical stock repeat. PSS includes runtime pages and pools.

## Does it cost more to serve requests?

Three rotated rounds used two launches of the same stock binaries and
one split launch. Each process served three successive groups of 1,000
sockets, with 96 measured GETs per socket. All **2,592,000** replies
passed. The [sustained driver](../run.py) calls its candidate `lazy`.
That label means split here. All builds use the same idle buffer policy.

| Store | Median GET/s | Total server CPU µs/GET | Release p99 ms | Client dispatch p99 ms | Exchange p99 ms |
|---|---:|---:|---:|---:|---:|
| stock | 154,490 | 11.77 | 11.60 | 4.36 | 9.52 |
| split | 164,283 | 11.99 | 9.21 | 4.73 | 7.50 |
| repeat | 165,682 | 12.63 | 12.27 | 4.69 | 8.64 |

Each latency is the median of group p99s. Exchange includes loopback
and client work. Compared with the two controls' mean, total CPU/GET
rose **8.6%** in the first group and fell **9.6%** in the later groups.
The combined change of −1.7% was smaller than the control spread.

A second application used four concurrent senders over 1,000 connected
peers. Each of 18 launches checked 12,000 warmup and 20,000 timed
requests without reconnects, then swept every socket again. Medians
below come from three launches per cell. Allocations measure managed
bytes allocated during the interval divided by checked responses.

| Reply | Build | Allocated B/GET | CPU µs/GET | p99 µs | PSS MiB |
|---:|---|---:|---:|---:|---:|
| 3 B | stock | 384.07 | 14.58 | 169.5 | 48.12 |
| 3 B | split | 288.48 | 12.96 | 128.7 | 45.18 |
| 3 B | repeat | 384.08 | 14.30 | 124.1 | 47.92 |
| 64 KiB | stock | 388.08 | 33.21 | 449.9 | 50.56 |
| 64 KiB | split | 288.09 | 36.74 | 258.7 | 48.19 |
| 64 KiB | repeat | 387.00 | 35.49 | 444.3 | 50.66 |

Allocation fell in all six pairs. CPU rose in two of three rounds for
each size. The host shared a four-CPU quota. The store used CPUs 0–4
with its load generator. The four-sender test separated client CPUs
0–1 from server CPUs 2–3. Timing needs an independent repeat, including
Native AOT, before drawing a speed conclusion.

## Why keep the change experimental?

[RFC 9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2)
allows an empty line before the request. WireLab ignores one. Input
can stop immediately after that CRLF. Stock calls Fill again outside
the incomplete-line catch. Removing only this second prefetch still
accepts a subsequent GET but changes a silent close to 400.

[First.lean](First.lean) proves the three abstract callers agree on
unfinished heads for any count of completed lines and partial bytes.
The altered caller differs exactly on EOF immediately after the ignored
CRLF. This assumes a non-consuming Fill, one reader and no earlier error
or cancellation. [link.py](link.py) checks selected compiled call sites,
the awaited replacement, its branch and shared local. It passes the
observed presence of a retry prefetch to Lean for the split build and
the deliberate omission. The inspector, mapping, runtime await behavior
and interpretation of EOF remain trusted.

[Parked.cs.in](Parked.cs.in) checks 13 schedules per build, including
pipelined input, cancellation and the original 10 ms deadline after
progress at 6 and 9 ms. The omission changes the observed event from
TransportFailed to Rejected. This records stock policy.

The shipping [head extractor](../../../../../verification/head_path.py)
accepts stock and rejects lift and split. The [EOF extractor](../../../../../verification/eof_path.py)
accepts stock and lift. Split moved the filters out of Session. The
experiment checks for these exact failures. Adoption still requires
reconnecting the compiled head, body, error, timeout and handoff paths,
checking ownership of the cancellation registration and running the
full server suite. No shipping proof or listener changed.

## Replay or repeat

Replay the aggregate files from the repository root without dumps.

```bash
source env.sh
pkg=bench.deployment.heap
mod=$pkg.sustained.parked
dir=bench/deployment/heap/sustained/parked
python -B -m "$mod.report"
python -B -m unittest "$mod.test_parked" "$pkg.sustained.test_sustained" "$pkg.sustained.receive.test_receive" "$pkg.sustained.split.live.test_live"
lean -DwarningAsError=true "$dir/First.lean"
```

For new samples start with the [Linux x64 build](../../../#reproduce-on-linux-x64)
in `$out`, SDK 11.0.101 and runtime 11.0.1. The driver reuses the
deployment fingerprints and client. It extracts server revision
[7b391216](https://github.com/davidfowl/wirelab/tree/7b391216).
Use the variables above. Keep the work directory private.

```bash
set -e
umask 077
work=$(mktemp -d)
export DOTNET_ROLL_FORWARD=Major XDG_DATA_HOME="$work/local"
dotnet tool install dotnet-gcdump --version 11.0.756701 --tool-path "$work/bin"
export PATH="$work/bin:$PATH"
tool=$(dirname "$(find "$work/bin/.store/dotnet-gcdump" -name dotnet-gcdump.dll -print -quit)")
dotnet build "$dir/../split/live" -c Release --disable-build-servers -p:ToolDir="$tool"
dotnet build verification/inspect -c Release --disable-build-servers
python -B -m "$mod.build" "$work" "$out"
python -B -m "$mod.check" "$work"
run_store() {
  taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py python -B -m "$@"
}
run_store "$mod.measure" "$work" profile
mv "$work/profiles.json" "$work/initial.json"
run_store "$pkg.sustained.run" "$work/sources/stock" "$work/sources/split" "$work/trials.jsonl"
run_store "$pkg.sustained.run" "$work/sources/stock" "$work/sources/split" "$work/idle.jsonl" --idle
run_store "$mod.measure" "$work" prompt
run_store "$mod.measure" "$work" profile
python -B -m "$mod.report" "$work"
```
