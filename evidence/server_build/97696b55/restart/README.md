[RC8](../) · [Operations #10](https://github.com/davidfowl/wirelab/issues/10) · [Observations](dotnet.json)

# Can we tell which POST survived an origin restart?

**Yes, for these three uploads.** We used one running nginx and the
first [C# load build](../load/dotnet.json) throughout. Both the original
and replacement ran with 64 slots, 32 MiB of upload credit and a 96 MiB
managed heap limit. Each client started a two-byte POST on a fresh
connection. The [private route](../../../../bench/soak/origin/paced.conf.in)
disables upstream retries.

| POST | What the supervisor did | What the client received |
|---|---|---|
| 1 | Started a second copy on the occupied port with the first upload pending. The challenger reported address in use and exited by SIGABRT. The original listener kept the same socket inode. | After sending the last byte, 200, checksum reply `2 285` and EOF. |
| 2 | Waited for the origin to charge both bytes, then killed the original process with one byte still withheld. | nginx returned 502 and a 158-byte error body. |
| 3 | Restarted the same binary on the same port. Checked a new listener inode and all 32 MiB available. | 200, checksum reply `2 345` and EOF. |

The nginx log has one upstream attempt per tag. The replacement counted
three completions, the POST and two direct credit checks. It returned
all credit and drained on stdin EOF. The killed process supplied no
final counters. A proxy failure alone cannot say whether an application
performed a durable action. The [sum handler](../../../../bench/soak/csharp/Program.cs)
has no such action.

On 31 December 2026, on two shared Linux CPUs, we observed the 502
**1.45 ms** after observing process exit. The replacement had full
credit at 362.57 ms. We verified its reply at 372.64 ms. These times
include observer scheduling and describe one run. The supervisor waited
for the failed POST before restarting. This does not measure automatic
failover or establish an outage bound. The [cross-version rehearsal](../rollout/)
and approval of a production fallback remain separate.

## How is the result checked?

The [driver](check.py) checks the archive and proxy before starting and
after drain. The [replay](test_restart.py) compares identities, process
exits, upload credit, routing and response bytes with the pinned records.
Codex reviewer `review24` independently checked the archive, nginx and
template digests, responses and observation order offline.

[Connected](../../../../spec/vigil/origin_restart.vigil) at one listener,
three processes and three POSTs. The [trace](../../../../spec/vigil/traces/origin_restart.trace)
has nine ordered observations. One tick separates successive marks
regardless of elapsed time. Vigil catches the two modeled mistakes of
taking the incumbent down on a failed bind and replaying the interrupted
POST on the replacement. The Python checks supply the process and wire
evidence. The model does not prove the general restart behavior of nginx,
the operating system or .NET.

From the repository root with the [pinned tools](../../../../docs/guide.md),
use the [original load-dotnet.zip](../archives.csv), [nginx 1.31.12](../interop/SHA256SUMS)
and new output paths. Only the loopback rehearsal starts processes.

```sh
python3 -B -m unittest evidence.server_build.97696b55.restart.test_restart
vigil/bin/vigil judge spec/vigil/origin_restart.vigil spec/vigil/traces/origin_restart.trace --unit ms
export DOTNET_PROCESSOR_COUNT=2
python3 -B tools/netns.py taskset -c 0,1 prlimit --nofile=512:512 \\
  python3 -B -m evidence.server_build.97696b55.restart.check \\
  --archive "$archive" --nginx "$nginx" --output "$report" --trace "$trace"
vigil/bin/vigil judge spec/vigil/origin_restart.vigil "$trace" --unit ms
```
