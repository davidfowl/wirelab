# What does one more G cost at capacity?

Keep the original #303 admission threshold strictly below one second
from connect start through the verified response. Keep every split
failure. The [listener policy](https://github.com/davidfowl/wirelab/blob/2f56e30b/spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
allows retiring a silent client, and protects unfinished requests.
RFC 9112 §§9.3.2 and 9.6 cover response order and announced closure.
The slot cap and time target are local.

On the same eight slots, complete eight initial GETs. Seven include
the first G of the next request. Vary only whether the eighth GET
also includes a G. Allow 300 ms to settle. Queue one waiter.

- With one silent owner, expect its EOF and a correct waiter reply
  within one second. Complete the seven pending GETs on their
  original sockets and check another GET on each and the waiter.
- With eight incomplete requests, withhold the first possible suffix
  until at least 1050 ms after waiter start. Check for no readable
  socket or EOF before it. Expect the deadline to fail. Then finish
  the eighth request, verify the response and EOF, and check the
  waiter and all seven other clients as before.

The second case is a deliberate counterexample to an unconditional
guarantee. It cannot explain an ordinary miss. Record the original
deadline verdict apart from the protocol checks. A response under
one second with all eight requests unfinished fails isolation. No
retries. Use shipping native Blood, native Rattle and .NET 11 C#
at 2f56e30b and the isolated Blood candidate. Use the same client
on two CPUs and keep server and client process CPU and peak server
RSS separate. Do not rank speed.

## Does the retiring client return its half of the socket?

The first pair left the client open through waiter verification.
After the suffix all four builds took roughly another 100 ms.
[Staged teardown](https://github.com/davidfowl/wirelab/blob/2f56e30b/spec/TEARDOWN.md)
gives each server 100 ms after output shutdown for late bytes.
Before inferring a delay in selection, try the same eight protected
owners with the first suffix scheduled at 925 ms. Read the eighth
reply and EOF concurrently with the waiter in both arms. Only change
whether the client closes immediately on that EOF. Expect an announced
closing reply in both arms. Predict a miss with the client left open
and a pass with prompt close, if scheduling leaves enough of the
remaining 75 ms. Keep all verdicts even if this fails. Leave server
drain behavior unchanged. The original split client closes after EOF
and reconnects. This control does not reconnect the departing peer.

## Results

Milliseconds from connect attempt to verified waiter reply, forward
then independent reverse. The last two columns use the 925 ms suffix.
The first two vary one byte. Each cell holds two separate launches.

| Build | Silent eighth | G until 1050 ms | Open after EOF | Close on EOF |
| --- | ---: | ---: | ---: | ---: |
| Blood | 149.45 / 150.74 | 1152.21 / 1152.05 | 1027.01 / 1026.98 | 934.63 / 928.87 |
| Rattle | 151.03 / 151.07 | 1154.55 / 1155.24 | 1027.42 / 1027.90 | 927.03 / 929.56 |
| C# | 76.45 / 84.33 | 1156.65 / 1154.19 | 1031.84 / 1029.39 | 930.16 / 935.27 |
| Blood, four watches | 150.65 / 149.75 | 1157.19 / 1152.65 | 1026.91 / 1027.12 | 926.87 / 927.23 |

Changing the retiring client's behavior alone flipped all eight
near-deadline verdicts. Actual suffix attempts were 926.02–926.62 ms
after waiter start. From that attempt to verification took 0.85–9.23 ms
with prompt closure and 100.88–105.80 ms otherwise. In the open case
the client had already observed EOF 99.19–103.06 ms before verification.
That fits the drain policy. Keep the drain against late input.
The ordinary [split client](../../../../tests/library/idle_slots.py)
already closes promptly after EOF. These results cannot dismiss any
of the [ten ordinary split misses](armed_idle.md). When investigating
a miss, first check whether any owner even attempted the final suffix
in time, then distinguish its closing reply and EOF from actual reuse.

Across [forward](eighth.jsonl), [reverse](eighth_reverse.jsonl),
[teardown](teardown.jsonl) and its [reverse](teardown_reverse.jsonl),
all 792 replies passed the existing Hello status, length, framing and
body checks. All 24 eighth owners with a prefix got an announced closing
reply. All 32 runs preserved seven owners plus the waiter for reuse.
All four files replay with status 1. The 16 missed deadlines stand.
Reviewer rattle_watches independently ran both reverse orders from
an archive of 3d8b809b plus the new driver using the same binaries.
An initial offline test caught a short file while its writer was still
running. The complete capture passed validation without a traffic retry.

## Limits

[The driver](eighth.py) observes readability including EOF while
holding the suffix. The near-deadline control uses a second thread to
read the retiring socket. A close return timestamp can follow waiter
verification on another CPU. These clocks cannot establish when a
server read the G, observed FIN, released a slot or started service.
They do not exclude a transient extra internal slot. Each run records
client and server process CPU separately around the wait, server peak
RSS through reuse, and monotonic connect, send and verification times.
The CPU window includes client work, such as the second reader, on
its respective process clock. There is no throughput inference.

[Lean](Eighth.lean) proves the lower bound given distinct occupied
slots, no other departure and service before verification. The executable
checks the necessary ordering against all 32 histories. [TLC](Eighth.tla)
explored 56 states with a single waiter, seven withheld suffixes and
representative times around one second and 1050 ms. It permits instant
retirement and arbitrary delays. It found both a 999 ms pass and a
1000 ms miss with one silent owner. Four faults break the rule, including
admitting a ninth owner and rounding an exact second into a pass.
[Vigil](../../../../spec/vigil/refill_news.vigil) model checked the
protected deadline and the two idealized drain schedules in 24 and 34
states, catching four mutants. The drain comparison models two independent
histories with zero scheduling and transport cost and no failures.
No build marks were judged. None of these models establish liveness.

## Repeat

Use the [native setup](natural_vacancy.md#repeat), a fresh absolute
output directory and an exclusive timing lock. The Blood export needs
the workspace's Blood sources for checking. The initial partial export
omitted them. Check and lint passed with the full source set, with
existing advice. C# used SDK 11.0.101 and only the example's public
capacity option changed in the temporary export. The listeners use
their default workers and no address limit. For Rattle we ran audited
native actions for :hello with compiler revision 3237c149, cached
component dependencies and matching verdict and executable. The
ordinary Bazel target is shown below. Keep both outputs beside each
other. The [pins](eighth.py) reject different builds.

```bash
m=bench.blood.current_refill.global_watch
base=2f56e30bf7b2ad4cc33511fbcb2a7696146351e3
git archive "$base" '*.blood' src/blood examples/blood src/csharp examples/csharp \
    Directory.Build.props global.json src/rattle | tar -xC "$out"
mkdir "$out/db"
(cd "$out/examples/blood" && blood --db "$out/db" check &&
    blood --db "$out/db" lint && blood --db "$out/db" build -o "$out/blood")
sed -i '/^    MaxConnectionsPerAddress =/i\    MaxConnections = 8,' "$out/examples/csharp/Program.cs"
(cd "$out" && dotnet build examples/csharp -c Release --disable-build-servers \
    -p:UseSharedCompilation=false -p:PathMap="$out=/wirelab")
(cd "$out/src/rattle" && bazel build --lockfile_mode=error :hello)
python -B -m "$m.armed_idle" "$out/armed" --example
apps=("$out/blood" "$out/src/rattle/bazel-bin/hello" \
      "$out/examples/csharp/bin/Release/net11.0/Example.dll" "$out/armed")
taskset -c 0,1 python -B -m "$m.eighth" "$out/eighth.jsonl" --capture "${apps[@]}"
taskset -c 0,1 python -B -m "$m.eighth" "$out/teardown.jsonl" --drain --capture "${apps[@]}"
python -B -m unittest "$m.test_eighth" "$m.test_eighth_model" "$m.test_held_prefix" "$m.test_cutoff"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```

Use fresh filenames and add `--reverse` for the other order.
For offline replay omit `--capture` and its four arguments.
