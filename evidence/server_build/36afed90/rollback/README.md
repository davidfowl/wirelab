[Server RC3](../) / [Automatic fallback #455](https://github.com/davidfowl/wirelab/issues/455)

# Can every GET succeed while an origin fails?

**Yes.** Stopping the C# and Blood examples caused two upstream 502s.
All 8,237 client replies were HTTP/1.1 200 with exactly `Hello World!`
because nginx supplied the same body. **The Rattle rehearsal failed before
the planned stop.**

| Example | Healthy forwards out of 2,000 | GETs during outage | Fallbacks | First failed GET start to observed switch off | Selected after switch off | Forwarded after switch off |
|---|---:|---:|---:|---:|---:|---:|
| C# | 18 | 117 | 1 | 6.226 ms | 22 | 0 |
| Blood | 20 | 120 | 1 | 4.740 ms | 13 | 0 |
| Native Rattle | Unknown | Skipped | Unknown | Unknown | Skipped | Skipped |

The [results](results.jsonl) include the time the monitor returned.
The driver could see the switch turn off before the monitor finished
cleanup. The elapsed time excludes the wait from origin exit until
the first sampled failure. The sample is random and each row is one
observation. Neither time is a guaranteed deadline.

Each completed run kept one client connection open through the switch. Its next
GET and 1,999 more over new connections stayed local. The
[accounting controls](../../../../bench/rollout/canary/automatic/test_account.py)
passed all four cases, including a downstream 200 hiding an upstream
attempt after switch off.

## Why is Rattle still open?

The [original driver](https://github.com/davidfowl/wirelab/blob/36afed90a746b7d270e275e4166d9ff14231e6fb/bench/rollout/canary/automatic/run.py#L76-L84)
raised `RuntimeError: unexpected early stop` after checking all 2,000
initial client replies. Either the origin had exited or the monitor
had finished, possibly both. A downstream 200 cannot tell us whether
nginx had already used its fallback. The driver discarded the temporary
edge log. The last row in the results records this exception and the
phase reached. Null means unobserved.

The planned outage and post-stop requests never ran. The nginx, example
and verdict hashes still matched. Keep this first failure. The
[updated driver](../../../../bench/rollout/canary/automatic/#what-if-the-rehearsal-stops-early)
now records each observation separately. Seven offline checks passed.
A successful retry could not explain the original stop.

## Which rollback did we test?

The [1% rule](../../../../bench/rollout/canary/nginx.conf.in) applies to
one read-only route on private loopback. It switches back to a static
reply. It gives no evidence about replacing an application with an older
binary, completing writes in flight, or meeting deadlines during sustained
load. Keep [the rollout gate](https://github.com/davidfowl/wirelab/issues/10)
open.

## Reproduce

Use the [RC3 revision and verified archives](../) on Linux x86-64.
Extract the first example from each archive, including the files beside
the C# DLL. Restore execute permission to native programs. We used
Python 3.12.14, .NET 11.0.1 and nginx 1.31.12 from the
[reference comparison](../../75667cb5/interop/SHA256SUMS).
The nginx SHA-256 was
`a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140`.
Check it and the example files against their records before and after.

Set `nginx` and `app` to the absolute paths of the proxy and one
example (`Example.dll` or `hello`). The [driver](../../../../bench/rollout/canary/automatic/run.py)
owns both processes. Run once for each available example.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 nginx app
python3 -B -m unittest bench.rollout.canary.automatic.test_account
python3 -B tools/netns.py taskset -c 0,1 python3 -Bu - <<'PY'
from bench.rollout.canary.automatic import run
from pathlib import Path
import json, os
app = Path(os.environ['app'])
cmd = ['dotnet', app] if app.suffix == '.dll' else [app]
print(json.dumps(run.run(Path(os.environ['nginx']), cmd, run.exercise)))
PY
```
