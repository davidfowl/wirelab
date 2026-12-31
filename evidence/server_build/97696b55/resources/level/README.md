[RC8 resources](../) · [First run](dotnet.json) · [Idle observation](tail.json)

# Does returning upload credit also release the memory?

**Credit recovered in every wave. Resident memory stayed above startup.**
The first [20 waves](dotnet.json) passed the memory checks and failed the
thread check. Use the same budgets on the isolated host. The short waves
answer a question about repeated reuse of the upload budget. They cannot
qualify the [ten-minute service workload](../../../../../bench/soak/origin/#release-limits).

On one .NET 11 process we repeated the [mixed upload test](../) without
forcing collection. Each wave held eight nearly complete 4 MiB uploads,
received a refusal and served a GET, reset one upload, replaced it and
finished all eight. The last GET and all 32 MiB of credit returned in
a median 152.02 ms and at most 807.68 ms after releasing the final bytes.
We observed two socket descriptors after every wave. All 160 upload
checksums and 40 GETs through nginx matched. With 123 queries for free
credit, the 323 completions, 20 overloads and 20 transport failures
account for every exchange. Codex reviewer `driver24` independently
recomputed the first run from the saved observations.

## Why did memory pass and threads fail?

Use the [existing soak rules](../../../../../bench/soak/run.py) from the
first wave. Take a quiet sample after at least two seconds without traffic.

- **RSS** peaked at 144.26 MiB against 176 MiB allowed. The highest quiet
  readings in waves 1–10 and 11–20 were 125.98 and 131.22 MiB. Growth was
  4.15% against 10% allowed. Comparing just the first and last quiet
  readings gives 48.45% growth. The increase was concentrated early in
  the run. These readings cannot tell us how much memory was still live.
- **Threads** started at 18 after the first wave. More than four extra
  threads across three consecutive samples fails the check. Waves 14–16
  had 23, 24 and 24 threads. All five windows ending in waves 16–20
  failed. A two-second gap gives the pool little time to retire workers.

## What happened when traffic stopped?

In a [second process](tail.json) we also counted Linux tasks named
`.NET TP Worker`. The thread rule failed again, this time in windows
ending at waves 10–20. At the last wave, 8 of 24 threads were pool
workers. Then we stopped all queries for 90 seconds.

| Time since the last quiet sample | Total threads | Pool workers | Socket descriptors | RSS |
|---|---:|---:|---:|---:|
| 1.00 s | 24 | 8 | 2 | 117.02 MiB |
| 11.19 s | 23 | 7 | 2 | 116.98 MiB |
| 18.24 s | 16 | 1 | 2 | 116.79 MiB |
| 90.57 s | 16 | 1 | 2 | 116.79 MiB |

The process count and task names were sampled in sequence and can
change between reads. This shows the pool shrank after traffic stopped.
Leave the pool settings alone. Apply the thread check at the planned
30-second cadence on the isolated host. Keep both short-run failures.

**The second run also failed a socket check.** Before wave six we saw
three socket descriptors against the two at baseline, zero active TCP
peers and no pending data. Every quiet sample returned to two. The
descriptor walk and the TCP table are separate reads after a credit
query. This record cannot identify the third socket. On the isolated
run, retain socket identities at a mismatch. Do not discard that sample
or wait for a better one. The process drained, all 40 proxy attempts
matched and the peak was 127.71 MiB.

## How to repeat

On 31 December 2026 we used the same [archived inputs](../#repeat-on-linux)
on two shared CPUs with a 96 MiB managed heap limit. Set the descriptor
limit before launch. Use a fresh path for each output. Run once as shown
and once with `--observe-tail` to include the idle observations. A missed
limit exits nonzero and keeps the record.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B tools/netns.py taskset -c 3,4 prlimit --nofile=512:512 \
  python3 -B -m evidence.server_build.97696b55.resources.level.repeat \
  --nginx "$nginx" --archive "$archive" --records evidence/server_build/97696b55 \
  --revision 97696b5577fd0298012d3521e4e7ba100a55830c --output "$output"
python3 -B -m unittest evidence.server_build.97696b55.resources.level.test_repeat
```

The offline tests require the recorded thread failure. They hold the
thread count constant in a copy to test the other limits independently.
