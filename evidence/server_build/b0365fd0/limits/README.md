[Server RC4](../) / [Shared upload limits #464](https://github.com/davidfowl/wirelab/issues/464)

# Does stopping one listener return its share of the upload budget?

**Yes, in all three RC4 builds tested.** Four listeners shared eight
bytes of upload credit. Each admitted a two-byte request. A third byte
for either of the two queued uploads had to come from another request.
Stopping the first listener returned two bytes. Both queued requests
still had to wait.

When a peer disconnected, the first queued request got `100 Continue`.
The other got its turn after a request finished. All four over-budget
probes got `503` followed by EOF. After the original requests and their
replacements were gone, a fresh three-byte upload succeeded. The free
balance at the [nine checkpoints](../../../../tests/server/admission/qualification/aggregate.py)
was 8, 0, 2, 1, 0, 3, 6, 8, 8 bytes on every server.

| First build | Highest observed VmHWM | RSS threshold | Most descriptors at a checkpoint | Sockets at start → queued → after reuse |
|---|---:|---:|---:|---|
| [C#](dotnet.json) | 40,916 KiB | 128 MiB | 62 | 9 → 13 → 8 |
| [Blood](blood.json) | 9,272 KiB | 48 MiB | 33 | 6 → 10 → 5 |
| [Native Rattle](rattle.json) | 5,972 KiB | 48 MiB | 26 | 7 → 11 → 6 |

Each process ended the check with one fewer socket because one listener
had stopped. Linux enforced a limit of 512 descriptors. The memory
thresholds apply to observations. At join, Blood's raw VmHWM fell from
9,196 to 9,124 KiB. Following [#259](https://github.com/davidfowl/wirelab/issues/259),
we kept the highest value seen across all readings, including those taken
while waiting for the sockets to settle. Codex reviewer `rc4_pair_audit`
independently checked the records, including all 61 settling readings.

The small budget makes the credit changes observable. This one schedule
cannot establish a global queue bound, exact charge ownership, a hard
memory ceiling or recovery under sustained traffic. See the [qualification
scope](../../../../tests/server/admission/qualification/) and
[resource gate](https://github.com/davidfowl/wirelab/issues/4).

## Which binaries ran?

On 30 December 2026, [harness e39a19bb](https://github.com/davidfowl/wirelab/commit/e39a19bbf8c61633f90c5dfbadb058813e58510b)
ran each first adapter from the [verified RC4 archives](../) once on
private loopback, Linux x86-64, two CPUs, Python 3.12.14 and .NET 11.0.1.
The native Rattle program matched its verdict. We checked the archived
files before and after the run. These measurements are separate from
the 3,908 schedules on each of the six builds.

From the repository root, replay the observations against the build
records without starting a server.

```sh
root=evidence/server_build/b0365fd0
for lang in dotnet blood rattle; do
  python3 -B -m evidence.server_build.limits --language "$lang" \
    --revision b0365fd051553415589b684d309304e088642a87 --root "$root" \
    --replay "$root/limits/$lang.json" || exit 1
done
```

Replay checks the adapter hashes, the C# library hash, limits and recorded
observations. It cannot recover missing measurements or independently
confirm that the OS enforced the limit.
