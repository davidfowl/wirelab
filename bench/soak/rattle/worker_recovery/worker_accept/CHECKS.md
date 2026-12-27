# Worker eligibility during a listener handover

[Policy and results](README.md) · [Reproduction](#reproduction)

## Which change matters?

The [port](port.patch) replaces only context around the gate in
[§614](../active_return/active.patch). [Check the edited lines](port_check.py)
and the exact source hashes after applying the overlays to 2164d601.
That revision includes the [preparation and publication
change](../../../../../tests/server/shutdown/handover/rattle/) in
#276. No change to shutdown, admission or accept accounting. A
worker with a non-bell event registers as busy **before** looking up
a client. It releases the gate mutex before charging an accept or
taking the accept lock. A stale event can register and return without
starting a guest. Another guest handed directly to this worker keeps
the same registration.

With `b` workers registered, the port lets indices below `b + 2`
start polling for work. The [alternate policy](prefix.patch)
admits indices below `max(2, b + 1)`. At the same positive busy
count only index `b + 1` loses eligibility, provided that index
exists. The first registration keeps the limit at two. Each
subsequent registration with new count `b` notifies index `b`,
if present. This can defer committing pages on another worker
without reserving a worker for a particular client. A stranded
handler or failed wake could prevent the last handler arriving.
A lower free count can also change the listener's willingness
to wait for more bytes on the current connection.

These rules apply only at the gate. A pending 500 ms idle return
bypasses the gate. A timeout clears the flag before trying to
withdraw from the counted waiters. Cleanup loses if the worker
is the only waiter counted then. That worker can stay in epoll
indefinitely without another cleanup attempt until a guest rearms
it. A successful claim does not imply physical release, and
another counted waiter may already have work. Both builds retain
the [same guard](../keep_one/guard.patch) and ordinary final bell.

The two gated adapters share one compiled library and differ by
[one option](narrow.patch). They both include the [staging and
resumed-read repair](../worker_pages/CHECKS.md). Shipping lacks the
whole bundle. Only compare the two gated builds to estimate the
effect of narrowing the prefix. The switch, extra state and
activation gate remain outside shipping.

## Evidence and counterexamples

* [Prefix.lean](Prefix.lean) uses the earlier [worker
  count](../activation/Eligible.lean) for any finite pool. Given a
  correct ledger and distinct worker indices, the unregistered
  workers inside the prefix include at least one whenever one
  remains. At zero busy that bound is two or the pool size if
  smaller. `notify` identifies the newly eligible index, and
  `bypass` rules out pending or stopping sleepers at the check.
  Assume bounded arithmetic without machine overflow, successful
  locks, worker survival and no lost notifications. A free index
  may still have an event in hand. No deadline follows.
* [Narrow.tla](Narrow.tla) replaces eligibility and registration
  in the [active model](../active_return/Active.tla). With three
  workers TLC reached 3,128 states, or 1,605 when registrations
  cannot return until all workers have registered. It checked
  the ledger, correct sleepers, pending bypass, exact notices
  to sleeping workers, eventual exit and full booking when held.
  Assume weak fairness of each worker and the stop step, enough
  available events, eventual release and a reliable bell. The
  model abstracts guarded timeout results, allocator behavior,
  syscall cost and kernel scheduling. It does not compose those
  transitions with the generation transfer model.
* [Controls](model.py) wake one index late, wake too many
  sleepers, strand a return, omit the final notice and leak a
  registration. All five fail. The extra-wake fault needs a
  fourth worker to expose both the wanted and unwanted notices.
  Another trace keeps index two asleep after one registration.
  A final stop can still leave a pending return unserved. A
  concurrent model run initially failed to load Naturals from
  shared temporary storage. The successful run uses a private
  Java temp directory.
* The [native held waves](capture.py) require all handlers before
  the first release, one leader per wave, exact response markers
  and lengths, two waves using the same sockets, then EOF and
  clean shutdown. A permanently hung participant prevents
  success. Timeouts apply to individual operations. There is no
  common deadline or guarantee about order, thread identity or
  fairness across arbitrary schedules. Only the separate
  [blocking adapters](../activation/hold.patch) contain this route.
* [First polls](wake.py) uses four fresh connections spaced
  200 ms apart. For each handler thread strace supplies the
  time of its first epoll entry and its marked request read.
  Count distinct entries before each connect. Replay requires
  the read for each client before the next connect. These
  timestamps rely on the host wall clock and syscall formatting.
  Polling before a cut does not show continuous availability,
  the worker index, a particular notification or a blocked
  handler at the exact cut. A separate [timer trace](../active_return/timers.py)
  keeps the two-wave expiry check for all four workers.
* [The transfer adapter](handover.patch) opts into the same
  narrower library. It uses four workers and four slots on
  `go` for the spare and racing schedules, retaining `tight`
  at two and `go 1` at one. Keep the [14 prior assertions](../../../../../tests/server/shutdown/handover/rattle/replay.py)
  on replies, intervals, shutdown and generation ownership.
  This is one block, with different capacity in those cases.
  The soak adapter never requests preparation. Transfer rows
  use the existing schema without a binary digest. The enclosing
  captures pin the transfer executable separately. These rows
  depend on invoking the recorded command on that executable.
* Replay keeps the [§630 checks](../worker_pages/CHECKS.md#checks-and-limits)
  on pause and crossing widths, held credit, worker waits,
  shutdown, request progress and cold measurements. Each arm
  has 64 workers and 32 MiB credit in the cold runs. Task reads
  include probes. The poll bound assumes no other reads of
  matching size and one consumption of each planned request. It
  applies only to the fixed-count groups. The observer reads
  VmRSS, mappings and task counters separately. It cannot map
  an allocation to a task, identify every release or time its
  effects. A sampler can miss a peak between observations.

## Reproduction

The recorded run used Linux x86-64, pinned Rattle
`3237c1496bb7566637d2bacf51c67d8c984d4e56` and WireLab 2164d601,
Rattle source tree `dc30e89014c4a72547af2e3079692b4ceca2a7d6`.
The [previous Bazel query](../worker_pages/CHECKS.md#reproduction)
already covered both `:activation` and `:soak`. Its JSON SHA-256 is
`018d824970479c03be9d560fa8c5d4059f54b14ad6a6f57ca56ae57ba72796d2`.
The BUILD file, component sources and auditor were unchanged.
Reaudit the graph against each tree. Run library Interface, Bodies,
Contracts, Theorem and Typing separately for shipping and the
experiment. Run fresh adapter Bodies, Theorem, Verdict and Publish
actions for each executable, with a clean set of adapter outputs.
Check that room, shutdown and body sources reach the theorem, then
the contract and typing reach the adapter. Compare each binary with
its own verdict again before launch. This reuses the native compiler
and unchanged component outputs and trusts those cached artifacts.

These are equivalent full native build commands from a checkout
containing the experiment and the pinned history. The separate
blocking probe changes only the adapter. The build tree must see the
pinned tools in its parent directory as in this project's setup.

```bash
set -eo pipefail
source env.sh
m=bench.soak.rattle.worker_recovery
w=$PWD/bench/soak/rattle/worker_recovery
p=$m.worker_accept
out=$(mktemp -d)
n=$out/native
mkdir -p "$n" "$out/work" ../scratch/wire
ln -s "$(realpath ../.tools)" "$out/.tools"
python -B -m "$p.port_check"
git archive 2164d601 src/rattle | tar -xC "$out/work"
stage() {
    git -C "$out/work" apply "$w/$1.patch"
}
publish() {
    local app=$1 target=${2:-soak}
    (cd "$out/work/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build "//:$target")
    local src="$out/work/src/rattle/bazel-bin/$target"
    cmp "$src" "$src.verdict"
    cp "$src" "$n/$app"
    cp "$src.verdict" "$n/$app.verdict"
}
publish shipping
for change in parked_collect/charged shared_stage/shared idle_return/idle keep_one/guard \
              resident_entry/park worker_pages/cross worker_accept/port worker_accept/prefix; do
    stage "$change"
done
publish port
stage worker_accept/narrow
publish narrow
stage activation/hold
publish narrow_hold
git -C "$out/work" apply --reverse "$w/worker_accept/narrow.patch"
publish port_hold
git -C "$out/work" apply --reverse "$w/activation/hold.patch"
stage worker_accept/handover
publish transfer activation
cc -std=c17 -O2 -Wall -Wextra -Werror "$w/process_pages/launch.c" -o "$n/launch"
(cd "$n" && sha256sum shipping port narrow port_hold narrow_hold transfer launch >hashes)
```

Use fresh output paths. Keep each rejected capture. If a Linux host
refuses namespace creation as ours did, coordinate exclusive use of
loopback and omit only `python tools/netns.py`. Keep the same CPU
set and launcher bytes in the independent reverse archive.

```bash
trial() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -u -m "$@"
}
trial "$p.wake" "$n" >"$n/wake.jsonl"
for arm in shipping port narrow; do
    probe=shipping
    if [ "$arm" != shipping ]; then
        probe=handoff
        trial "$m.active_return.timers" "$n/${arm}_hold" >"$n/$arm-timers.jsonl"
    fi
    trial "$m.resident_entry.control" "$probe" "$n/$arm" --trace >"$n/$arm-trace.jsonl"
    trial "$m.room.eight.refund.parked.capture" Rattle "$n/$arm" >"$n/$arm-credit.jsonl"
    trial "$m.resident_entry.control" "$probe" "$n/$arm" >"$n/$arm-waits.jsonl"
done
trial tests.server.shutdown.handover.rattle.run "$n/transfer" >"$n/transfer.jsonl"
trial "$p.capture" "$n" "$n/first" || echo "first returned $?"
# From a separate archive, exporting n and using the same trial function
trial "$p.capture" "$n" "$n/review" --reverse || echo "review returned $?"
python -B -m "$p.replay" "$n"
```

Offline verification uses Lean 4.19 and the pinned TLC jar. The
default replay pins [the archive identities](hashes). With a
different directory it requires consistent identities within the
new run. The historical wrong-width and middle-reading controls
stay in their original tests.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery
w=bench/soak/rattle/worker_recovery
p=$m.worker_accept
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
for proof in active_return/Poll keep_one/Guard shared_stage/Stage; do
    lean -DwarningAsError=true "$w/$proof.lean"
done
for test in tests.server.shutdown.handover.rattle.model.check "$m.active_return.model" \
    "$m.idle_return.model.check" "$m.room.eight.refund.parked.model.check" "$p.model"; do
    python -B -m "$test"
done
python -B -m unittest "$p.test_gate" "$p.test_replay" "$m.worker_pages.test_pages" "$m.resident_entry.test_entry" \
    "$m.active_return.test_active" "$m.process_pages.test_pages" "$m.shared_idle.test_replay"
python -B -m "$p.replay"
```
