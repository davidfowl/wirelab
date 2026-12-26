# Does the Host-only slowdown repeat on a socket?

The [earlier in-process run](../field-names) saw higher CPU and elapsed time in five of eight default-tiering pairs. On Linux loopback both rose in three of eight pairs, then four of eight in an independent checkout. **The evidence is inconclusive.** A repeat on a quiet host remains open under [#5](https://github.com/davidfowl/wirelab/issues/5).

## What did we compare?

The [builder](build.py) compiles the same Store application once at 8ef1c4a against b80abd6. We deploy that application twice. Only Http11.dll differs. The second library at 3fddb28 recognizes common field names and splits coding lists over spans. The [binary hashes](builds.json) matched on the independent rebuild. Both runs used .NET SDK 11.0.101 and runtime 11.0.1.

The [driver](run.py) pins one serial client to CPU 1 and the server to CPU 3. Each connection sends 63 Host-only GETs and one more with Connection: close. Every three-byte response must pass the [existing Store checks](../../library.py), including fields, date, framing, body and final EOF. Each process serves 32 warmup connections and 64 measured connections, or 2,048 and 4,096 requests. Eight pairs per tiering mode alternate which DLL runs first. Each capture contains 32 launches. All 262,144 measured requests passed across the two captures.

Before measuring, [#153](https://github.com/davidfowl/wirelab/issues/153) retained the #149 decision rule. Flag a tier if CPU and elapsed time both increase in at least seven pairs **and** each median paired increase exceeds 5%. The reviewer repeat crossed both magnitude limits. It missed the repetition limit.

| Capture | Tiering | Median paired CPU change | Elapsed change | Both higher | p99 change |
| --- | --- | ---: | ---: | ---: | ---: |
| [First](first.jsonl) | Default | +2.187% | −2.910% | 3/8 | −7.0% |
| [Independent](repeat.jsonl) | Default | +5.478% | +6.208% | 4/8 | −0.7% |
| First | Disabled | −13.507% | −7.388% | 2/8 | −3.8% |
| Independent | Disabled | −12.330% | −11.523% | 2/8 | −12.5% |

Reviewer `replay151` ran the independent capture from a separate checkout at f5481ca. The two captures used the same meter source. Meter binary hashes differ between captures and stay fixed within each. A native compiler bootstrap shared this machine. We observed no cgroup throttling during the measured windows. Scheduler interference and differences in compilation timing remain possible.

## Why do the p99 numbers look different?

With default tiering the median of eight process p99s rose from 231.484 to 280.894 µs, then from 225.264 to 271.038 µs. Within each capture only four paired p99s rose. The table takes the percentage change **within** each pair before taking the median. Comparing the two column medians discards the launch pairing. The p99s include client scheduling, connection setup for the first request, and checking EOF on the last. They describe a closed-loop workload with a single outstanding request.

The [report](report.py) also prints absolute process CPU per request, client CPU, throughput, managed bytes, peak RSS and scheduling waits. Process CPU includes runtime and measurement activity. The meter brackets the workload with two snapshots, so allocation and worker wait cover a slightly wider interval. Peak RSS includes startup. Client wait uses the Python thread's Linux schedstat. Worker wait sums named pool workers still present at the end. Missing threads and pending probes are in the raw records. These counters cannot assign a particular slow reply to a worker.

## Reproduce on Linux

Choose two different CPUs in your affinity mask and fresh paths. With network namespaces disabled, reserve port 18125 and run the driver directly. The repository port lock serializes cooperating tests. A new capture stops on an exchange error and records the failing launch. The reporter rejects an incomplete series.

```sh
source env.sh
d=bench/dotnet/host-loopback
python -m unittest "$d/test_report.py"
python "$d/report.py" "$d/first.jsonl" --manifest "$d/builds.json"
python "$d/report.py" "$d/repeat.jsonl" --manifest "$d/builds.json"
python "$d/build.py" ../scratch/new-host
python tools/netns.py python "$d/run.py" ../scratch/new-host ../scratch/new-host.jsonl --cpus 1 3
python "$d/report.py" ../scratch/new-host.jsonl --manifest ../scratch/new-host/builds.json
```

Early replay accepted impossible durations and inconsistent meter summaries. The tests now reject a response longer than the run, missing or truncated meter intervals, altered counters and wrong DLL identities. The reporter checks arithmetic and consistency. Reproducing the application behavior requires live requests.
