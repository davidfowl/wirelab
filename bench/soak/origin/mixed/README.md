# Which steady offers reached the origin?

**All three rehearsals missed the schedule.** The [paced driver](../proxied.py)
scheduled 1,800 steady offers through nginx. For every one of the
1,617 it started, the client checked the reply and the log showed
one successful upstream attempt. The remaining 183 never started.
A report based on completed requests alone would miss every one.

| #471 application | Checked of 600 | Skipped while busy | Skipped late | Lowest lane count (of 30) | Due to checked p99 |
|---|---:|---:|---:|---:|---:|
| [C#](csharp.jsonl) | 478 | 87 | 35 | 23 | 521.50 ms |
| [Blood](blood.jsonl) | 576 | 2 | 22 | 28 | 176.56 ms |
| [Native Rattle](rattle.jsonl) | 563 | 1 | 36 | 27 | 156.76 ms |

[Replay](../../arrivals/#which-start-windows-expired) assigns a skip to
a busy lane when its previous exchange was still outstanding at expiry.
Otherwise the driver was late. Neither determines which process was
responsible. Of 183 skipped slots, 152 were due in the first second
and the other 31 in the last 100 ms. The last slots expire at cutoff.
Keep those misses. Continuous traffic and a separate driver are needed
to distinguish startup and cutoff effects from sustained performance.

Each [driver exited 1](status.txt). Each origin returned all 32 MiB of credit and
reported a clean shutdown. All three observed p99 values exceed
the proposed 100 ms. No steady request got a 503. The separate burst of
16 four-MiB uploads returned 16 successes on C#, seven on Blood and
seven on native Rattle. Both remaining groups of nine got an upstream
503 after 100. These burst counts come from response headers and bodies.
Only steady requests have per-offer log checks.

## What counts as a refusal?

The [private configuration](../paced.conf.in) adds the upstream status
to final replies. A steady request carries its schedule number to
nginx, which records it and removes it before forwarding. The [checker](../attempts.py)
requires the right method, path, one expected upstream address, one
upstream status and a matching final status for that number. It accepts
out-of-order completions. Each attempted offer needs exactly one row.

* A fixed or chunked upload can receive a [100 then an empty origin 503](../#can-nginx-send-100-when-the-origin-is-full).
  Count that as refused. A 100 alone says nothing about admission.
* A [local 503](../#can-two-nginx-workers-share-one-request-limit)
  fails the offer. So do a refusal on a GET, a mismatched body, a retry
  and an absent or duplicate log entry. Preserve the rest of a failed
  lane as unattempted.

The [response](../test_proxied.py) and [log](../test_attempts.py)
controls exercise both refusal paths offline. [Vigil](../../../../spec/vigil/proxy_continue.vigil)
models the 100 and final status separately. The live observer does
not connect its events to the model. Each file retains the offer
timings and the summary from the live comparison. Replay can rebuild
the timing statistics. It cannot reconstruct the temporary nginx log.

## Repeat one window

On 30 December 2026 [53b6f26f](https://github.com/davidfowl/wirelab/commit/53b6f26f7ae354f3b07732ce756040641e18b9dc)
ran one three-second window per [older application](../../arrivals/SHA256SUMS)
on Linux loopback. All three shared CPUs 0 and 1 with the driver and
nginx 1.31.12 during their respective runs. We used two nginx workers,
the [shared 56-request limit](../#can-two-nginx-workers-share-one-request-limit)
and a two-second nginx header timeout. Slow headers now exercise the
proxy. Background stalls, disconnects and bursts ran alongside 20 steady
lanes. Neither the [direct trial](../../arrivals/) nor these observations
can rank servers or qualify the [four-vCPU profile](../).

With the [soak programs](../../progress/#repeat) built, set `nginx`
to the executable. Use a new output file per run.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 DOTNET_GCHeapHardLimit=0x6000000
python3 -B -m unittest bench.soak.origin.test_proxied bench.soak.origin.test_attempts
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.soak.origin.proxied \
  "$server" "$nginx" --seconds 3 --rate 200 --output "$out"
```

Exit 0 checks the single window for exchange errors, missed starts,
progress, the two-second small GET limit, returned credit and shutdown.
The [updated driver](../recovery/) also checks recovery before stopping
nginx. The original three records lack those readings. Neither version
can score the full service budgets alone.
