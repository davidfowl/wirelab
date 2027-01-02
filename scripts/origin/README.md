# Who keeps the origin running?

The [RC10 writer](https://github.com/davidfowl/wirelab/blob/65a2276205b3ba8774af704f70c7cc923979a944/bench/soak/csharp/Program.cs#L47-L58)
starts draining when its stdin reaches EOF. With the usual service stdin
of `/dev/null` that can happen at startup. Giving the reload helper the
only writer would stop the origin when the helper exits.

Each [service](wirelab-origin@.service) owns one [wrapper](service.py).
The wrapper keeps the write end open until the service manager requests
a stop. A short-lived helper can check both ports and exit independently.
The unit uses `KillMode=mixed` so the initial SIGTERM goes to the wrapper.
The wrapper closes the pipe and waits for the origin's exit status.

| Deadline | Owner | Result |
|---|---|---|
| Two seconds from application shutdown | RC10 | The listener reports whether it drained. |
| Four seconds from handling the first stop signal | Wrapper | Kill a stuck child and report failure. An observed premature exit also fails, even with status zero. |
| Six seconds from the manager's stop request | systemd | Outer limit for the unit, including a stuck wrapper. |

These deadlines overlap. The two seconds beyond the application grace in
each layer allow for scheduling and exit. The clock in the wrapper starts
when Python handles the signal. Only the manager can enforce the outer limit.

## Resource ownership

```text
wirelab-origin@8100.service        4 CPUs, 512 MiB total, no swap
├── wrapper                       Python, owns stdin
└── origin                        one dotnet process, owns port 8100
```

The [resource check](../../bench/soak/origin/limits.py) requires a single
process in a fresh leaf. The unit requests delegation of CPU, cpuset and
memory controllers. systemd places the wrapper in its own subgroup.
The child creates a sibling, applies the same limits and enters it before
executing dotnet. The parent caps both together. A missing delegation,
an existing leaf or a failed move stops startup. Keep the unit's peak and
pressure events alongside the origin's measurements. A leaf sample alone
excludes wrapper cost.

The template targets Linux with cgroup v2, systemd 254 or later and CPUs
0–3. It expects Python 3.11 or later at `/usr/bin/python3`, .NET 11.0.1 at
`/opt/wirelab/dotnet/dotnet`, the wrapper at `/opt/wirelab/service.py` and the verified
[writer files](../../evidence/server_build/b9923a21/resources/writer/measured.json)
together in `/opt/wirelab/origins/8100/` for instance 8100. Each dynamic
service user needs read access. Use separate ports and immutable directories
for the two generations. Keep the origin private behind nginx.

`Type=exec` only confirms that Python started. Before routing to a new
generation, check the child PID from the origin leaf with
`python3 -B -m bench.soak.origin.limits "$pid"` and verify a fresh reply
with the expected body credit. The unit does not decide when to switch or
retire a generation. That still needs the nginx handoff checks in
[#10](https://github.com/davidfowl/wirelab/issues/10).

## Reproduce the checks

Use the [RC10 writer archive](../../evidence/server_build/b9923a21/resources/archives.csv)
as `writer`. Set `out` to an empty directory. The live test needs a private
network namespace and four available CPUs. It starts the wrappers directly
and leaves service management and real cgroup enforcement to a separate test.

```bash
set -eo pipefail
source env.sh
systemd-analyze verify scripts/origin/wirelab-origin@.service
python3 -B -m unittest scripts.origin.test_service bench.soak.origin.test_limits bench.soak.origin.test_resources
vigil/bin/vigil check spec/vigil/origin_service.vigil
vigil/bin/vigil mutants spec/vigil/origin_service.vigil
python3 -B -c 'from spec.vigil.check import origin_service; origin_service()'
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
prlimit --nofile=512:512 python3 -B tools/netns.py taskset -c 0-3 \
  python3 -B -m scripts.origin.live "$writer" > "$out/live.trace"
vigil/bin/vigil judge spec/vigil/origin_service.vigil "$out/live.trace" --unit ms
```

The [live test](live.py) holds a two-byte POST after the first byte.
After the first listener closes, its accepted connection stays open.
The second service must answer while the upload is held and again after
the first service stops. Require the original checksum, EOF, four
completed exchanges per service, no other outcomes and both zero exits.
The [Vigil trace](../../spec/vigil/origin_service.vigil) checks order.
Its ticks are ordinal and give no wall-clock guarantee.

## Test the service manager and nginx together

The [Azure workflow](../../.github/workflows/azure-tests.yml) uses one
disposable Ubuntu 24.04 VM per workload. The [guest](guest.sh) starts
the systemd units in their own network namespace. The units, nginx and clients share
four CPUs and a private loopback. Each service has its own memory cap.
The private upstream serves a stateless fixture. This is a lifecycle
test on private loopback. A live run provisions billable Azure resources.

| Rollout workload | What it exercises |
|---|---|
| `units` | Two copies of RC10. Stop one while the other serves a request. |
| `managed` | RC9 → RC10 writer → fresh RC9. Offer 200 requests/s for 720 seconds through the [two-worker nginx configuration](../../bench/soak/origin/paced.conf.in). |
| `queue` | Same switches in a separate run. Before rollback, hold 64 direct uploads on the new RC9 service and fill its private accept queue with 1,024 tagged GETs. |

On each switch, a [disposable helper](switch.py) checks the old route,
tests a staged file with the pinned nginx executable, replaces the file
and sends one SIGHUP. The first helper acknowledges the signal. The
rollback helper dies after signalling and before answering. A missing
acknowledgement cannot authorize a second signal. The observer checks the
master's sender and worker notices, a held POST on the old service and
a fresh GET on the new one. It releases the upload and requires both old
workers to retire before requesting a stop. The recorded times tell us
when events were observed. An idle worker could exit before the observer
learns the helper has died.

In [queue mode](queued_switch.py) the driver checks the same listener
before and after helper loss using both `ss` and the TCP table. It checks
the original replies, EOF, the listen counters and all three sets of
application totals. Only the direct client needs 2,048 descriptors.
The origins keep 512 each. The 1,024 connections bypass nginx deliberately.
The proxy still limits requests to 56.

```bash
# Preflight only. Choose units, managed or queue.
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main \
  -f mode=rollout -f workload=managed -f provision=false
```

For a live run, follow the [Azure runbook](../azure/) for approval, the
reviewed commit, launch, collection and teardown. Preserve the original
ZIP, verify its digest and check the outer receipt. Set `out` to the
`service/` directory in the verified guest result. Check `machine.txt`,
the three per-port manifests for a switch and both exit codes in
`exit.txt`. The first code is the exercise, the second is cleanup.
Only `0 0` can pass. Use the block for the corresponding workload.

```bash
set -eo pipefail
source env.sh
# units
python3 -B -c 'from scripts.origin.receipt import check; import sys,json; check(json.load(open(sys.argv[1]))["samples"])' "$out/report.json"
vigil/bin/vigil judge spec/vigil/origin_service.vigil "$out/live.trace" --unit ms

# managed
python3 -B -m scripts.origin.rollout --replay "$out" | cmp - "$out/service.trace"
vigil/bin/vigil judge spec/vigil/service_reload.vigil "$out/service.trace" --unit ms
vigil/bin/vigil judge spec/vigil/worker_retirement.vigil "$out/switches.trace" --unit ms

# queue
python3 -B -m scripts.origin.queued_switch --replay "$out/queue.json" | cmp - "$out/queue.trace"
vigil/bin/vigil judge spec/vigil/service_queue.vigil "$out/queue.trace" --unit ms
```

## Rehearse RC12 under systemd

Use [RC11](../../evidence/server_build/d994cb7c/archives.csv) on port 8100,
[RC12](../../evidence/server_build/d51511ae/archives.csv) on 8101 and a new
RC11 process on 8102. RC11 is the rehearsal partner. It missed the
[allocation limit at 100/s](../../evidence/server_build/d994cb7c/resources/)
and needs a separate production fallback decision.

| Workload | What the original requests must show |
|---|---|
| `managed-rc12` | 200 offers/s for 720 seconds. Promote after 30 seconds and roll back after 660. Score all 24 windows, both held uploads, replacement replies and three service drains. |
| `queue-rc12` | Fill all 64 slots and queue 1,024 GETs on the **fresh RC11** before rollback. Kill the helper after signalling. Check the same listener, all waiting replies and the held RC12 upload. This does not measure a full queue on RC12. |

Choose one workload. Set `reviewed_sha` to the full reviewed main commit.
The preflight checks the pinned archives without provisioning. Each live
workload requires separate authorization under the [Azure runbook](../azure/).
Leave `revision` and `rollout_rss_sha` empty.

```bash
gh workflow run azure-tests.yml -R davidfowl/wirelab --ref main \
  -f mode=rollout -f workload="${workload:?}" -f reviewed_sha="${reviewed_sha:?}" -f provision=false
```

After verifying the original ZIP and collection digest, set `results` to
the extracted guest directory. From the reviewed checkout, check the
receipts, per-port files, actual VM size, supervisor, nginx, cleanup and
recorded trace. Judge only the corresponding Vigil scenarios.

```bash
set -eo pipefail
source env.sh
python3 -B -m scripts.origin.review "${results:?}" "${reviewed_sha:?}" "${workload:?}"
out="$results/service"
if [[ $workload == managed-rc12 ]]; then
  vigil/bin/vigil judge spec/vigil/service_reload.vigil "$out/service.trace" --unit ms
  vigil/bin/vigil judge spec/vigil/worker_retirement.vigil "$out/switches.trace" --unit ms
else
  vigil/bin/vigil judge spec/vigil/service_queue.vigil "$out/queue.trace" --unit ms
fi
```

The [lifetime check](receipt.py) follows each unit from readiness through
both reads at each milestone. A decrease in reported high water fails
the rehearsal. The 176 MiB process and 384 MiB group limits apply at
each read, with the 384 MiB cap also applied to the wrapper and origin
together. The historical allowance below never applies here. Keep failed
captures and verify Azure teardown separately. A successful rehearsal
leaves separate-host performance and release approval open.

## What happened on January 1, 2027

These are historical GitHub-hosted observations. The original ZIPs
contain the files directly. They predate the [Azure workload migration](https://github.com/davidfowl/wirelab/issues/536)
and cannot qualify a deployment.

- [Units, first attempt](https://github.com/davidfowl/wirelab/actions/runs/53195189659)
  failed because `ip netns exec` hid the cgroup mount. Entering only the
  network namespace with `nsenter --net` preserved the controller file.
  [The next run](https://github.com/davidfowl/wirelab/actions/runs/53195320262)
  passed with four completed exchanges per unit. [#532](https://github.com/davidfowl/wirelab/issues/532)
  records the readiness readings and hashes.
- [Rollout](https://github.com/davidfowl/wirelab/actions/runs/53196152699)
  **failed** the same memory guard described below. The fresh RC9
  process reported 41,352 then 41,348 KiB. All 144,000 scheduled requests
  passed. Due-to-check p99 was 3.659 ms. Both held uploads finished and
  both services retired in order. Cleanup passed. The retirement trace
  is available, but the failed replay cannot produce a service trace.
  See [#533](https://github.com/davidfowl/wirelab/issues/533).
- [Queue](https://github.com/davidfowl/wirelab/actions/runs/53197259590)
  **failed**. All 1,024 GETs and 64 uploads finished. RC10 reported
  41,704 then 41,700 KiB for `VmHWM` while its cgroup peak stayed at
  12,136,448 bytes. The [lifetime counter check](../../bench/soak/origin/observer/)
  rejected the result. Cleanup succeeded. Replay the JSON alone to
  reproduce the error. No passing trace was issued. See
  [#534](https://github.com/davidfowl/wirelab/issues/534).

RC9 is a rehearsal partner. Its C# library source is identical to RC10's.
Reverting the writer would leave a shared library defect in place.
[Operations review](https://github.com/davidfowl/wirelab/issues/10) still
needs an approved fallback and a decision on the evidence below. These checks do
not establish [separate-host performance](../../bench/soak/origin/split/).

### What changes with a 4 KiB tolerance?

David accepted a bounded tolerance for reported memory use. For these
two archives I chose **one decline of at most 4 KiB per process lifetime**.
That is one base page on the test hosts. It is an engineering tolerance,
not a guarantee of Linux measurement accuracy. The choice came after
seeing the observations. Keep the original failed statuses.

The [separate assessment](assessment.py) accepts only the two original ZIP
digests. It reproduces the strict rejection, checks cleanup, each binary
manifest, every request and all resource samples. It reads readiness,
then each primary reading and its second service snapshot in order.
Any second decrease fails even after recovery. There is no allowance
for a ceiling breach, CPU or cgroup peak regression, identity change,
pressure event or failed exchange. The original 176 MiB process and
384 MiB group ceilings remain. The assessment also applies 384 MiB to
the whole unit, including the wrapper.

| Run | RC9 start | RC10 writer | Fresh RC9 | Largest unit peak |
|---|---:|---:|---:|---:|
| 53196152699 | 0 KiB | 0 KiB | 4 KiB | 48,287,744 B |
| 53197259590 | 4 KiB | 4 KiB | 0 KiB | 22,675,456 B |

Each cell under a process shows the downward movement of its reported
high-water mark. In the queue test the starting RC9 also fell from
40,452 to 40,448 KiB within one milestone. The original guard compared
only primary readings. Checking both reads makes this extra drop visible.

Both handoffs meet this narrow [#535](https://github.com/davidfowl/wirelab/issues/535)
criterion. The original strict validator still rejects them. Nothing
changes for a new run, a different build or the separate-host budget.

```bash
set -eo pipefail
source env.sh
python3 -B -m unittest scripts.origin.test_assessment bench.soak.origin.test_memory_observer
# Point these at the original Actions ZIPs, without repacking them.
python3 -B -m scripts.origin.assessment "$rollout_zip" |
  vigil/bin/vigil judge spec/vigil/service_reload.vigil /dev/stdin --unit ms
python3 -B -m scripts.origin.assessment "$queue_zip" |
  vigil/bin/vigil judge spec/vigil/service_queue.vigil /dev/stdin --unit ms
```
