# Four overlapping uploads

**The listener reserved 48 MiB in every wave.** With the same request sizes, the three processes ended the eighth wave with very different resident memory footprints. A working admission counter alone cannot tell us how much memory to provision.

| Public server | Median server CPU per wave (ms) | Initial RSS (MiB) | Final RSS (MiB) | Final VmHWM (MiB) |
| --- | ---: | ---: | ---: | ---: |
| C# | 632.0 | 31.3 | 261.2 | 261.2 |
| Blood | 99.5 | 2.0 | 130.2 | 130.2 |
| Native Rattle | 95.1 | 0.7 | 19.0 | 35.0 |

[Raw samples](uploads.csv) from one shared Linux machine, four CPUs of quota and a 16 GiB memory limit. Each server ran in one process for eight successive waves. All socket counts returned to their own baseline after each wave. Blood's end RSS was stable from wave four onward in this sample. C# finished the last wave at its highest observed RSS. The measurements cannot distinguish reachable data, garbage awaiting collection, the managed array pool, allocator caching or fragmentation. See [request storage in C#](../src/csharp/BodyBuffer.cs) for a concrete reason decoded bytes and memory can differ during an exchange.

[Follow the C# investigation](csharp/uploads) to see the weak-reference and array-pool measurements, the change to request storage and four paired runs against this version.

## Replay

Build the [three public examples](../tests/library#application-boundary-tests), then run from the repository root on Linux with loopback and access to the child processes' /proc entries.

```sh
source env.sh
python -m bench.uploads --trials 8 > /tmp/uploads.csv
```

[The driver](uploads.py) starts one server at a time. It pauses two fixed and two chunked 8 MiB echoes one byte before the end of their content. The [admission policy](../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) reserves twice 8 MiB and twice 16 MiB. A separate GET must finish. After 100 ms the driver samples RSS, completes all four requests and pipelines a final GET on each socket. It checks distinct binary echoes, successors, EOF, a fresh probe and socket recovery. The pause establishes outstanding requests. Kernel buffering means we cannot infer how many bytes the parser has already read.

CPU includes all server threads during each wave, including probes, excluding launch and the wait for socket recovery. RSS comes from smaps_rollup and VmHWM from status. Linux updates those counters differently, so a high-water reading can be slightly below a sampled RSS. Timing, collection and allocation vary between runs. These eight waves do not establish a memory ceiling, throughput ranking or sustained behavior.

## Measured builds

The run used .NET SDK 11.0.101 in Release mode, Blood 0.0.19 at `5e13f0cd` and native Rattle actions replayed from the Bazel graph with previously built dependencies. The Rattle executable matched its verdict byte for byte. The experiment used the public example sources in the revision adding this report. These are SHA-256 hashes of the measured files.

```text
a54e61007a9696f134c304333fc30f6a75eb23309f2b93e73a41d597d92ebe82  Example.dll
bdd9889872f6f64ba20c0e28cd5eb4f0b031ee6a6c8926f12cae69fa3f0963df  Http11.dll
c3a395673a3ccaa4791a2ae13f275ed3852a59ebff0a7602a53df927b6b045ea  examples/blood/hello
6470590c39b97aecdf76274bacf75955201a0085ce9f996559e20cb386395f0d  src/rattle/bazel-bin/hello
```
