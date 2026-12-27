# How many idle connections should one waiter cost?

RFC 9112 [§9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows asynchronous closure. Under [WireLab policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
retiring an idle owner requires both a full listener and another client
waiting. For #303 test whether one persistent new client displaces exactly
one idle owner, even if the per-turn budget allows two or more.

Keep the one-second deadline from before connect to a complete reply.
Verify another GET on every surviving and newly admitted connection.
With no waiters expect no losses. Compare eight and sixteen slots, with
one and two waiters, in both orders. At eight a single retirement spends
the entire budget. At sixteen only the guarded refill should stop after
one when the queue empties. The [final-check omission](../public_refill/veto.py)
previously passed the eight-place public tests. Keep its failures, the
original listener's results and the [previous timing misses](../public_refill/).
Exercise the existing five handover changes without changing their oracles.

Add a third table size before running that comparison. At 24 slots
the turn budget is three. With one waiter, predict three retirements
on stock, two if the refill omits the last demand check, and just one
on the guarded refill. If the omitted check causes an empty accept,
the listener should see the spare slot and stop the loop. Two waiters
should make the first two cases agree again.

## A limit on the batch does not measure demand

The [listener integration](listener/) repeats this experiment after changing the live path. “Shipping” below refers to the original listener.

One queued GET displaced three idle owners in the [original loop](https://github.com/davidfowl/wirelab/blob/3d50286b30693fa538d9823d6fce79b0faff237b/src/blood/room.blood#L655-L688).
It checks demand before the loop and checks each old peer for new bytes.
It can close a whole share before the next accept. The two checks answer
different questions. An idle peer can be safe to retire even after the
reason for retiring it has gone away.

The [disposable listener](../return_seat/build.py) accepts between
retirements and accounts for a worker releasing a place. Only the last
demand check differs between that refill and the omission (`veto`).
With that check removed, one more owner can go. An unsuccessful accept
then leaves an empty place, so the fullness check stops further losses.
This is the first size in this matrix that separates all three outcomes.

| Eligible | Waiting | Shipping closes | Guarded refill | Omission |
|---:|---:|---:|---:|---:|
| 8 | 1 | 1 | 1 | 1 |
| 8 | 2 | 2 | 2 | 2 |
| 16 | 1 | 2 | 1 | 2 |
| 16 | 2 | 2 | 2 | 2 |
| 24 | 1 | 3 | 1 | 2 |
| 24 | 2 | 3 | 2 | 3 |

Zero waiters cost zero places throughout. Each cell agreed in both
orders. The 54 ordinary trials kept 12 failures with 14 extra closures.
All 54 arrivals finished in time. Every remaining peer answered again.
The [standalone check](guard.py) repeated the 24/1 result on three fresh
processes. [Its rows](guard.jsonl) add two failures and three extra
closures. The four diagnostic trials add two failures and two extra
closures. Count those separately from the main comparison.

[nginx drains reusable connections in batches](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1442).
That is a design comparison only. One-for-one retirement is a stricter
local goal than the shared batch ceiling. This exercise concerns Blood's
watcher. [Rattle holds one accepted peer and C# checks candidate stamps](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot).
These results give no verdict on another listener.

## Does preserving peers pay for itself?

| Across 18 ordinary trials per arm | Reuse GETs | Worst admission ms | Worst connect through send ms | Server CPU ms | Client CPU ms | Max sampled PSS KiB | Max peak RSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| Shipping | 280 | 430.625 | 0.865 | 118.210 | 167.993 | 1,935 | 2,588 |
| Guarded refill | 288 | 353.430 | 10.022 | 179.178 | 136.862 | 1,944 | 2,604 |
| Omission | 282 | 160.845 | 4.860 | 18.905 | 40.362 | 1,940 | 2,596 |

The refill saved eight connections versus shipping. Server CPU rose in
these totals. The short runs had large variation in both processes and
other builds shared the host. They do not establish a speed ranking or
the cost of reconnecting. The [original driver](../../../tests/server/admission/handover/window/watch/batch/run.py)
runs the listener on CPU 1 and client on CPU 0. Client offsets in ns
span pre-connect, request sent and complete reply verified. They include
client scheduling. Process CPU totals cover the burst through verification,
excluding startup, idle settling and reuse GETs. PSS brackets the burst
and settling. Peak RSS includes startup. Handover uses its own driver
with access to both CPUs.

The guarded example also passed all three [handover phases](handover.jsonl)
with progress for every client. Both silent-close changes were caught.
The other changes announced too early, closed without demand or cut
a pipeline (53 cuts). The original verdicts stand. Replay additionally
requires every baseline phase to show progress with no losses, EOF
notices or cuts. These bounded passes leave the [four delayed eighth
arrivals](../public_refill/) over one second. Keep #303 open.

## From a decision to the next worker

[Turn.lean](Turn.lean) proves that a confirmed turn with budget b and
q available clients spends min(b, q) with the check and min(b, q+1)
without it. A whole batch differs from the latter exactly when q+1 < b.
This assumes fixed demand, successful immediate admission while demand
remains, no other departures, no intervening claims and eligible owners
throughout. The projection explicitly counts two turns for 8/2 and no
turn for zero demand. Replay executes Lean and compares all nine triples
to the sockets. The theorem does not verify native scheduling.

[Trace](trace.py) changes the example to record peer addresses and
adds output even inside the lock. Use it for order only. Replay joins
accepted client indices to seat and acceptance time after the startup
probe. A single watch thread records notice N, confirmed turn T,
demand D (1 present, 0 negative or unavailable, 2 omitted), retirement R,
accept A and successful registration and storage S. W records a worker
visit. E means no peer returned and the recorded rearm was zero.
Neither a negative poll nor an empty attempt proves why it failed.
For [one waiter](trace.jsonl#L1-L2), both showed D R A S. Only the
omission continued to R E. Assuming no unrelated arrivals, first D
comes after the client starts. Adding the client's receipt offset to D
gives an upper bound for checking W, not a shared start time.

The existing TLC [departure](../../../tests/server/admission/handover/window/watch/batch/departures/)
and [worker claim](../return_seat/) models passed at 146 and 68 distinct
states. Their stale demand, batch and duplicate promise witnesses remain.
They abstract queued clients and ownership, without TCP timing or
implementation refinement. The separate historical boundary check
covers 75 triples and 201 budgets on its own fixture.

## Reproduce

Use Linux x86-64, Blood 0.0.19 (5e13f0cd), Lean 4.19.0 and Python
3.12.14 with assertions enabled. Source `env.sh` and set `TLC_JAR` to
the repository pin. The example and library inputs at 2164d601 also
match the omission's 9eb7bbdd. Reviewer `blood_progress` independently
built the three ordinary executables at 79a00ee0 and ran the reverse
orders including 3a505077's wide cases. The binary hashes agreed.
The diagnostic and handover captures are single runs.

```sh
m=bench.blood.one_waiter
python -B -m unittest "$m.test_replay"
python -B -m "$m.replay"  # exits 1, 16 excess-loss cases including guard and trace
python -B -m bench.blood.return_seat.model
d=tests.server.admission.handover.window.watch.batch.departures
python -B -m "$d.model"
python -B -m "$d.boundary"
```

Use an empty executable work directory. On this host namespace creation
was denied. We omitted the launcher under an exclusive loopback lock.
Retain each failure and run the following commands individually.
Each ordinary order and the trace exit 1. Handover exits 0 when all
five expected changes are caught. Only the guarded example passes guard.

```sh
out=$(mktemp -d)
python -B -m "$m.build" "$out"
python -B -m "$m.trace" "$out" build
run_case() { python tools/netns.py taskset -c 0,1 python -B -m "$@"; }
for order in first reverse wide-first wide-reverse handover; do
  run_case "$m.capture" "$out" "$order" > "$out/$order.jsonl"
done
run_case "$m.trace" "$out" capture > "$out/trace.jsonl"
for arm in stock refill veto; do
  run_case "$m.guard" "$out/$arm" >> "$out/guard.jsonl"
done
python -B -m "$m.replay" "$out"
```

Replay pins the archived executable digests and expected failures.
For a new Blood hello build run `run_case "$m.guard" /absolute/path/to/hello`
directly. A change to the expected outcome needs fresh observations.
