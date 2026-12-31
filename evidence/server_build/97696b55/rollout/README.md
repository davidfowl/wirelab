[Server RC8](../) · [Operations #10](https://github.com/davidfowl/wirelab/issues/10)

# Can clients keep working across promotion and rollback?

**Both round trips completed. Both missed demand.**
On 31 December 2026 the [first run](results.json) checked all 17,965
steady attempts. No client got a refusal or wrong reply. The driver
skipped 35 other offers, including four before the promotion began.
The last window missed 29 turns while waiting for earlier requests
and two on free lanes. The access log matched all steady attempts
and four additional probes. RC8 counted 5,998 proxied requests plus
three direct credit checks and drained without an error.

| Scheduled seconds | Checked of 6,000 | P99 start lag | Scheduled to checked p99 |
|---|---:|---:|---:|
| 0–30 | 5,996 | 49.18 ms | 134.19 ms |
| 30–60 | 6,000 | 27.52 ms | 81.16 ms |
| 60–90 | 5,969 | 45.98 ms | 129.08 ms |

| Direction | Reload to fresh GET | Reload to retiring host exit | Steady replies during that interval |
|---|---:|---:|---:|
| RC6 → RC8 | 143.19 ms | 195.56 ms | 45 |
| RC8 → RC6 | 123.78 ms | 167.74 ms | 34 |

All times include supervisor scheduling and polling. The windows
start with the offer clock. They span both versions at a switch.
The [demand limits](../../../../bench/soak/origin/#release-limits)
require zero skipped offers and p99 at most 100 ms in each window.
The driver exited 1.

## Did giving the driver a separate CPU suffice?

**No.** The [second run](separate.json) kept nginx and both applications
on CPUs 0–3. We moved the driver to CPU 4. All five CPUs still shared
one four-core quota. All 17,971 steady attempts and four probes passed.
RC8 reported 5,982 proxied requests plus three credit queries. The
outgoing hosts stopped 451.71 ms and 323.03 ms after their reloads.
The clients checked 87 and 67 steady replies within those intervals.
Again the driver exited 1.

| Scheduled seconds | Checked of 6,000 | Scheduled to checked p99 | CPU 4 steal time |
|---|---:|---:|---:|
| 0–30 | 5,998 | 91.56 ms | 8.94 s |
| 30–60 | 5,984 | 132.90 ms | 10.36 s |
| 60–90 | 5,989 | 65.50 ms | 7.23 s |

Four turns expired with a previous request outstanding. The other
25 expired with the lane free. Only four skips fell within the
one-second buckets containing a reload. Linux reported 26.53 s of
steal time on CPU 4 across the three intervals. That CPU-wide count
cannot say how long a particular request waited. We added the steal
samples and per-second skip counts for this comparison.

This checks the [retirement sequence](../../../../spec/ACTIVATION.md#when-can-a-proxy-retire-an-origin)
under continuing traffic. It does not cover idle connection reuse,
the background load in [#9](https://github.com/davidfowl/wirelab/issues/9)
or isolated hardware. RC6 remains a rehearsal build. Require an
approved fallback and a rollout meeting demand on the selected hosts.

## What was running?

One private nginx 1.31.12 master started two workers for each generation.
The [paced template](../../../../bench/soak/origin/paced.conf.in)
kept its shared limit of 56 and its upstream connection and buffering
settings. The driver added worker IDs to the access log and enabled
notices for the supervisor. Each .NET 11 JIT process had 64 slots
and 32 MiB of upload credit. The first copy of each retained load
program was staged and checked against its archive before and after use.

Twenty [paced lanes](../../../../bench/soak/paced.py) shared a clock
for 90 seconds at 200 offers per second. The mix was 70% small GETs,
15% downloads and 15% fixed or chunked uploads. Every operation used
a fresh downstream connection, including dial time. We checked bytes
or upload checksums, matched each tagged offer to exactly one nginx
attempt on the right origin and prohibited retries. The supervisor
started a new process at each 30-second boundary while the lanes kept
running. It never shifted due times to compensate for a slow reply.

For each switch a client withheld the second byte of an extra POST.
After SIGHUP and the first outgoing worker exit, a fresh GET had to
succeed on the replacement before the client finished the POST.
The [retirement rule](../../../../bench/rollout/receipts/reload/workers/)
requires two distinct graceful exits before the supervisor stops the old
origin. The driver checked both exit reports, the worker handling the
POST, the reply and all returned credit. RC8 also reported aggregate
exchange counts at drain. RC6 lacks that option.

## Reproduce

From a Linux checkout with the [pinned tools](../../../../docs/guide.md),
set `previous` and `candidate` to the [RC6 load ZIP](../../1b9c934e/archives.csv)
and [RC8 load ZIP](../archives.csv) for .NET. Use the [recorded nginx](../interop/SHA256SUMS)
and new paths for `report` and `trace`. Keep the exit status on a
demand miss. The order check still applies to a completed switch.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B -m unittest evidence.server_build.97696b55.rollout.test_run
python3 -B tools/netns.py taskset -c 0,1,2,3 python3 -B -m evidence.server_build.97696b55.rollout.run \
  "$nginx" "$previous" "$candidate" "$report" > "$trace"
status=$?
echo "rollout exit $status"
vigil/bin/vigil judge spec/vigil/worker_retirement.vigil "$trace" --unit ms
```

For the second run use `taskset -c 0,1,2,3,4` and add `--driver-cpu 4`
to the rollout arguments. The first run used the driver before those
sampling options and emitted its trace from the recorded switch times
after the demand check failed. The driver now prints the trace before
checking the demand verdict.

[Vigil](../../../../spec/vigil/worker_retirement.vigil) checks observation
order. All four traces passed. Each tick separates two events. The [driver](run.py) checks
times, bytes, exit notices, credit and routes live. The summary does
not preserve each turn or raw access log. The [controls](test_run.py)
exercise the assignment of requests and workers to generations.
