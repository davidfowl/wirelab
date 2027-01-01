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

The unit check validates syntax. The [placement tests](test_service.py)
use synthetic files and the existing release observer. Before relying on
the template, repeat with systemd as PID 1, inspect both real subgroups,
exercise stop and forced cleanup, and check a normal and an interrupted
nginx reload with the selected fallback. The same-build test gives no
cross-version rollback or separate-host load result.
