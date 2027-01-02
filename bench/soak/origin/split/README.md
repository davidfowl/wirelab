[Origin workload](../) · [Release limits](../#release-limits)

# Run the HTTP driver separately

A missed turn still counts when the load generator was late. Move it
off the origin host so that a busy client cannot spend the origin's
CPU budget. Keep nginx, the CPU observer and the private origin on the
same host, with only the origin in the four-vCPU, 512 MiB cgroup.

## What worked on RC8?

Five seconds at 100 offers/s on two shared CPUs, one process per role,
with the [RC8 load archives](../../../../evidence/server_build/97696b55/load/)
and nginx 1.31.12 on private loopback. Each row started fresh. The C#
process used .NET 11 JIT, two visible processors and a 96 MiB GC limit.

| Server | Checked | Upload refused | Skipped while busy | Skipped while free | Recovery |
|---|---:|---:|---:|---:|---:|
| C# | 408 | 0 | 22 | 70 | 1,431 ms |
| Blood | 466 | 0 | 3 | 31 | 1,188 ms |
| Native Rattle | 463 | 2 | 5 | 30 | 1,245 ms |

All three commands exited 1. Every attempt matched one nginx upstream
entry. All three origins returned the full 32 MiB of credit and drained.
All missed scheduled starts. These short checks exercise the handoff
only. They tell us neither the sustainable rate nor which server is faster.

To repeat one control using the retained load ZIP and nginx binary,
start in the repository root. Supply a new output directory.

```sh
revision=97696b5577fd0298012d3521e4e7ba100a55830c
records=evidence/server_build/97696b55
export DOTNET_PROCESSOR_COUNT=2 DOTNET_GCHeapHardLimit=0x6000000
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.soak.origin.split.host \
  --control --records "$records" --revision "$revision" --language dotnet --root left \
  --archive "$archives/load-dotnet.zip" --nginx "$nginx" --rate 100 --output "$out"
```

The control starts a child driver. It omits the candidate identity and
CPU verdict. The two records in `traffic.jsonl` retain individual turns
and the nginx log, including failed controls.

## How do we check the C# application limits?

Use the [external counter](Counter/Program.cs) with .NET 11 on Linux.
The counter opens one short EventPipe session before nginx starts
and another after recovery and nginx shutdown, before the last credit
query. Both sessions read the same process's cumulative
`System.Runtime` metric `dotnet.gc.heap.total_allocated`. This
approximate count includes allocations from meter setup and background
work. It excludes native allocations. Keep the raw readings and the
counter DLL hash. An ambiguous reading cannot establish a close pass.

The [queue observer](queueing.py) uses Linux procfs. It also needs
iproute2 for `ss` at the two endpoints. A zero reported listen limit
cannot establish the effective backlog. Each sample records its start
and finish. Allow at most a second from the beginning of a sample to
the end of the next. Each field can reflect a different instant.

Build the external counter outside the source tree. For a control
use a fresh directory and the same variables and environment as above.

```sh
dotnet build bench/soak/origin/split/Counter/Counter.csproj -c Release \
  --artifacts-path "$build" --disable-build-servers
counter="$build/bin/Counter/release/Counter.dll"
python3 -B tools/netns.py taskset -c 0,1 prlimit --nofile=512:512 \
  python3 -B -m bench.soak.origin.split.host --control --counter "$counter" \
  --records "$records" --revision "$revision" --language dotnet --root left \
  --archive "$archives/load-dotnet.zip" --nginx "$nginx" --rate 100 --output "$out"
python3 -B -m bench.soak.origin.split.application "$out"
```

The [RC8 control](../../../../evidence/server_build/97696b55/resources/observed/)
exited 1. The application replay always reports a control as unqualified.
A missing or inconsistent record exits 2. Do not give payload credit for
an unverified upload. See the [allocation formula](../#c-application-budgets).

## What can one VM measure?

For [#4](https://github.com/davidfowl/wirelab/issues/4), run the C# origin
alone in a fresh four-CPU, 512 MiB leaf with swap disabled. The child
driver, nginx and observers share the VM outside that leaf. Keep the
archived inputs, counter and fresh output directory from above.

```sh
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
python3 -B tools/netns.py prlimit --nofile=512:512 \
  python3 -B -m bench.soak.origin.split.host --local-resources \
  --origin-group "$leaf" --counter "$counter" --rate 200 \
  --records "$records" --revision "$revision" --language dotnet --root left \
  --archive "$archives/load-dotnet.zip" --nginx "$nginx" --output "$out"
```

The plan records `local_resources` before the first offers. The same
Linux monotonic clock serves both processes, so relative drift is zero.
The split protocol retains a conservative upper bound of 1 ppb and
one clock tick of reading error. Replay checks the stamp falls between
send and receive. The 20 continuous windows keep every missed turn.
An additional cgroup reading after recovery checks peak memory and
pressure through the final credit query. Keep the separate quiet waves
for thread recovery and RSS growth.

Use the same archive and application replay commands below. A clean
local observation exits 3 and cannot qualify sustained performance on
[#9](https://github.com/davidfowl/wirelab/issues/9). A miss or rejected
host exits 1. Incomplete or uncertain evidence exits 2.

## Which app should run for RC10?

Use the [measured writer](../../../../evidence/server_build/b9923a21/resources/writer/measured.json)
with the RC10 library. Download `writer-half-load.zip` from
[artifact 18345561612](https://github.com/davidfowl/wirelab/actions/runs/53002613578/artifacts/18345561612).
Set `archive` to its local path and `nginx` to the reviewed executable.
Keep both revisions in every command. The default load record selects
the earlier app. The preflight checks both copies in the ZIP, the kit,
the proxy and the launch arguments without starting a listener.

```bash
candidate=(
  --records evidence/server_build/b9923a21
  --revision b9923a213f3c5b19a75e137ca252a088fd195573
  --probe-revision 65a2276205b3ba8774af704f70c7cc923979a944
  --language dotnet --root left --archive "$archive"
)
python3 -B -m evidence.server_build.trial "${candidate[@]}" --nginx "$nginx"
```

Check for archive `8def3630`, `Http11.dll` `f0590cb2` and `Probe.dll`
`639105fd`. The selector checks full digests. For the private pair
described below, supply the counter, delegated group, clock bounds and
a fresh output path. Connect the control streams for the host command.

```bash
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
prlimit --nofile=512:512 python3 -B -m bench.soak.origin.split.host \
  "${candidate[@]}" --nginx "$nginx" --counter "$counter" --output "$out" \
  --origin-group "$leaf" --drift-ppb "$drift" --error-ns "$error" --rate 100
```

Repeat at 200/s and replace the rate option with `--stress` for 400/s.
Follow the [full schedule](../#release-limits). Check each result with
the same Bash array and both replay commands.

```bash
python3 -B -m evidence.server_build.trial "${candidate[@]}" \
  --plan "$out/plan.json" --replay "$out/traffic.jsonl" "$out/samples.jsonl"
python3 -B -m bench.soak.origin.split.application "$out"
```

## What does a separate host need?

Use two private test machines running the same harness revision. The
operator supplies a duplex byte stream between their standard input and
output, plus a private route to the single nginx endpoint. Neither role
opens a control listener or configures forwarding. Keep diagnostics on
stderr. Record the machines, route, endpoint correspondence and cost of
any forwarding. Keep both processes outside the origin group.

1. On the origin host, use the archive arguments for the chosen revision. Set
   the C# processor count to four. Keep the 96 MiB heap limit,
   `prlimit --nofile=512:512` and `--counter "$counter"` for C#.
   Run the host outside the private loopback control wrapper. Replace `--control` with
   `--origin-group "$leaf" --drift-ppb "$drift" --error-ns "$error"`.
   Supply positive, independently established [clock bounds](../#how-much-can-the-two-clocks-disagree).
   The host reports nginx's ephemeral loopback port on stderr.
2. Within two minutes, present that endpoint on the driver machine's
   loopback interface and connect the control streams. Start
   `python3 -B -m bench.soak.origin.split.driver "$local_port"` there.
   Use one exclusive, fresh endpoint and log per trial. Offer IDs
   repeat between trials. The log alone cannot prove machine placement.
3. Keep `plan.json`, `traffic.jsonl`, `samples.jsonl` and `score.json`.
   On failure preserve partial files and stderr. Replay independently
   with the original archive and records. For C# also run the
   application replay above and require both scores to pass.

For earlier single-revision builds, omit `--probe-revision` and use
their original load ZIP for both commands.

The [host](host.py) stamps the first driver message. The driver retains
send and receive times. [Calibration](calibration.py) includes all
asymmetric transit and drift through cutoff. The host saves the plan
before the idle sample. It sends permission only after the observer and
the origin agree on a listener. The driver must accept before its start.
Both receipts, the plan digest and the timed CPU observations must agree
on replay. The archive reader checks files again after drain.

The driver sends a small completion message before the full report.
The host charges the delivery delay, the whole clock uncertainty and
another five seconds of possible drift to recovery. It verifies a fresh
GET through nginx locally, checks credit and waits for the original
socket count and empty queues. This checks recovery at the proxy.
A failure on the route back to the driver needs separate evidence.

One service score covers a single uninterrupted 100/s or 200/s trial.
Release also needs repeated starts, stress observations, quiet memory
and thread checks, measured proxy costs and rollout in the
[release plan](../#release-limits). No separate-host run is recorded here.

## What did nginx cost?

For a separate driver, the [archive replay](../../../../evidence/server_build/trial.py)
requires two [Linux snapshots](proxy.py) in `traffic.jsonl`. They bracket
traffic through recovery or expiry. In `score.json`, divide
`proxy_cost.cpu_ticks` by `hz` for the combined user and system CPU
seconds. This interval includes setup after the first observation
and the final log check. Compare origin CPU against its own windows.

The RSS sums can count shared pages more than once. Read the individual
high water marks in master then worker PID order. They may peak at
different times. Replay rejects a missing or replaced process, decreasing
CPU counters or a proxy process in the origin cgroup. Endpoint readings
cannot prove continuous placement.

On 31 December 2026 the five-second [RC9](../../../../evidence/server_build/5fcf11ef/)
loopback control above used two shared CPUs without the allocation counter.
The master and two workers spent 182 ticks at 100 Hz. Their combined RSS
went from 4,392 to 5,864 KiB. Altering one worker's start time failed
replay. All 378 attempts matched the nginx log. The driver skipped 122
of 500 offers and exited 1. Only a control may share the origin cgroup.

## How do we observe overload?

Replace `--rate 200` with `--stress` on the separate host. Use the same
limits, clock checks, proxy and archive. The driver schedules 400/s for
600 seconds. It refuses a shorter stress run. Check all 20 windows and
keep every miss, including explicit refusals and late starts. Compare
latencies and queue depths with the service budgets to see where
performance degrades. Keep allocation and payload counts. The 100/s and
200/s allocation allowances only apply at their respective rates.

The archived trial and application replays return 1 for a miss and 2 for
incomplete or uncertain evidence. A stress record with no observed miss
returns **3**. Only a qualifying service tier can return zero. Stress
cannot substitute for either service trial.

The following offline check sent 240,000 synthetic turns through the
report encoder and replayed their timings. The 10,602,877-byte message
fit the 16 MiB channel. This measures report capacity only.

```sh
python3 -B -c 'from bench.soak.origin.split.test_driver import stress_report; row, size = stress_report(600); print(row["checked"], size)'
```

## Which clock limits go into a service trial?

Suppose two clocks can each deviate by one part per billion (ppb).
In one reference second a fast origin can advance 1,000,000,001 ns
while a slow driver advances 999,999,999 ns. Two ns divided by that
**driver** interval is just over two ppb. The smallest safe whole
number is **three**. This example is synthetic.

[Rate.lean](Rate.lean) proves the upper bound in both directions and
gives a counterexample for every smaller integer, assuming both rate
limits hold over the same reference interval. [The tests](test_budget.py)
compare the [calculator](budget.py) against the Lean function on 48 pairs.
They also check that an impossible opening fails before spending on VMs.
Even with zero transit, drift accumulates for three seconds of setup and
600 seconds of traffic. After charging the combined error and drift, the
observer needs **more than 50 ms** to begin. A real exchange can cost more.

Before dispatch, retain a JSON file with these fields for each service trial.

| Field | Reviewed input |
|---|---|
| `harness`, `archive_sha256` | Full reviewed main SHA and SHA-256 of the measured load ZIP |
| `revision` | For an explicit candidate, the full application commit from the dispatch. Omit only for the default RC10 writer. |
| `vm_size`, `rate` | `Standard_D4s_v7` and 100 or 200 requests/s |
| `reference` | Independent time reference common to both roles |
| `origin`, `driver` | One object per role with the six fields below |

For example, the [RC12 load application](../../../../evidence/server_build/d51511ae/archives.csv)
has revision `d51511ae8699eb29d245fb567d4023be4c765568` and archive SHA-256
`c9e1e99f5d1e491fb73fd7af729dd64a90eabc03e5d1f37392ce401e260fc245`.
The controller runs on main. The guest receipt for this workload starts
with `load <harness> <revision>`. Keep both commits in the review before
calculating its digest. The default RC10 dispatch writes the controller
commit twice. A failed load keeps its original exit code in either case.

Each role supplies `evidence_sha256` for its independent record and
`rate_ppb` as a whole-number upper bound. Round fractional rates up.
Use integer picoseconds for the total worst-case contributions across
the comparison, including both endpoints where applicable. Supply
`reference_ps`, `resolution_ps`, `bracket_ps` and `other_ps`. The
calculator sums both roles before rounding up to whole nanoseconds.
Keep the underlying readings, derivation and valid clock configuration
with the [review record](../observer/trials.md#separate-host-service-trials).

```sh
source env.sh
python3 -B -m unittest bench.soak.origin.split.test_budget
python3 -B -m bench.soak.origin.split.budget "$review"
# After collection, supply the digest recorded before dispatch.
python3 -B -m bench.soak.origin.split.budget "$review" \
  --review-sha256 "$review_sha256" --results "$extracted_results"
```

Keep the first output with the approved inputs. The second checks the
original file digest, harness, archive, rate and both bounds against the
load receipt, transport and plan. It reports the plan digest and preserves
the guest exit even for a failed trial. Retain both outputs with the run
ID and result archive digest. The calculator checks arithmetic only.
A reviewer must verify the evidence files, their independence and their
applicability on both fresh VMs through recovery. The plan alone cannot
establish these facts. Replay the full trial and application checks.

## Did the clocks stay within the plan?

An opening exchange can look right even if the clocks disagree later.
The [independent timing stream](witness.py) checks the planned range
from the first exchange through all 21 CPU boundaries and recovery.
In the [optional diagnostic](../../../../scripts/azure/#replay-the-second-timing-stream),
a separate SSH process runs one probe at a time without forwarding HTTP.
The workload starts only after the first reply. The final probe leaves
after both workload processes have exited.

For probe `i`, the origin records send time `sᵢ` and receive time `rᵢ`.
The driver reads `dᵢ` between those events. At every instant between
two consecutive driver stamps the origin clock must be at least `sᵢ`
and at most `rᵢ₊₁`. If the driver time in that interval is between
`a` and `b`, subtract opposite endpoints to bound origin minus driver.

```text
sᵢ − b  ≤  origin clock − driver clock  ≤  rᵢ₊₁ − a
```

Clip the first interval at the planning send. Split the interval crossing
cutoff and check both halves. Only the recovery half receives the existing
five-second drift allowance. Every interval must fit. The worst slack in
`timing.json` is the smallest remaining margin on either side. Negative
slack is inconclusive. Even perfectly aligned clocks can have probes
too far apart to establish the requested precision. At 5 ms spacing,
even ideal zero-delay observations of aligned clocks need a 5 ms
allowance for a whole interior interval. Never enlarge the allowance
to fit the probes.

This assumes nondecreasing clocks in the same time domains as the two
workload processes. It uses no symmetry or average network delay. It
cannot detect a shared pause or prove the independent rate and reading
bounds [required before launch](../observer/trials.md). Keep the original
plan, CPU and recovery checks. A covered interval never supplies a
service pass. See the [local observer cost](witness_control/) before
selecting a deployment.

## What did each host report?

Before the first probe and after the last, the [collector](host_clock.py)
reads each Linux guest's clock source, monotonic resolution in ns and
`timedatectl` synchronization flag. Between two monotonic timestamps it
reads `CLOCK_MONOTONIC_RAW` and the Hyper-V hardware clock via
[`/dev/ptp_hyperv`](https://learn.microsoft.com/azure/virtual-machines/linux/time-sync).
The timestamps bracket the **reads**. The three clocks have different
epochs. Never subtract one clock's absolute reading from another to
measure elapsed time.

The final `witness.jsonl` line carries both pairs in `clocks`, covered by
the stream digest. Replay checks each role against its own first and last
probe. A reversed bracket or a clock that went backwards invalidates the
record. A missing reading is `null`. A changed source or resolution,
missing input or unsynchronized guest appears in `clock_gaps`, even if
every probe interval was covered. The [Azure diagnostic](../../../../scripts/azure/#replay-the-second-timing-stream)
requires both checks. Leave guest permissions unchanged.

These two observations can contradict an assumed configuration. They
cannot rule out an intervening step or a shared pause. Hyper-V time can
share a source with the guest. A synchronization flag and a 1 ns tick
do not establish accuracy or independent rate bounds.

## What did the tunnel cost?

Use the original guest archive from the load run. Copy `Result SHA-256`
from its collection job and the reviewed main commit from the launch.
Use the original load ZIP as `archive`. For a dispatch with an explicit
revision, pass the full application commit from the clock review.

```sh
python3 -B -m bench.soak.origin.split.transport \
  "$results_tgz" "$result_sha256" "$reviewed_sha" "$archive" --revision "${revision:?}"
```

For the default [RC10 writer](#which-app-should-run-for-rc10), use its
`writer-half-load.zip` and omit `--revision`.

The [reader](transport.py) checks the archive digest, receipt, candidate,
plan, rate and VM sizes. Both Azure roles must match. Keep v5 and v7 reports
separate. Only v7 is in the current [trial plan](../observer/trials.md).
A missing or ambiguous timing record leaves the measurement incomplete.
Keep the original artifact even when the report cannot be produced.

Each `_cs` field is in centiseconds, the precision printed by GNU time
on the guest. For example, 308 user and 196 system centiseconds total
5.04 CPU seconds. This is a synthetic example.

| Field | Process timed |
|---|---|
| `forwarding_ssh` | SSH client on the origin, including setup, control messages, HTTP forwarding and the result transfer |
| `driver` | Remote workload process |
| `witness.ssh` and `witness.responder` | Optional second SSH client and its remote timing process |
| `witness.observer_cpu_ns` | Local timing observer, in nanoseconds |

`cpu_cs` sums the two printed CPU fields. The elapsed intervals overlap.
They include the workload and cannot be subtracted to find added latency.
Remote sshd CPU is unmeasured. Keep the tunnel in end-to-end latency.

`driver_exit` and `responder_exit` are the timed SSH command statuses.
If a driver connection fails, the pair can exit 2 even when the host
reported 1. The report keeps those results and the original guest exit.
Reading the times cannot qualify a trial. Replay the service, application
and any timing-stream checks separately. Rate 400 remains stress only.
