[RC10](../) · [Reproducibility #11](https://github.com/davidfowl/wirelab/issues/11)

# Did the strict jobs run the release library?

**Hold at 4/7.** The two builds of the C# kit agree. The strict jobs
rebuilt a different file from the same source. All 1,527 managed method
bodies match, including their headers and exception regions. Keep each
test credited to the exact file it ran on.

| File | SHA-256 prefix | Evidence |
|---|---|---|
| Kit and origin `Http11.dll` | `f0590cb2` | [Reader](../reader/), [writer](../writer.json), [public checks](../reader/public.json) and [cancellation](../rollout/cancellation.json) |
| Revised `Probe.dll` | `639105fd` | [Measured app](../resources/writer/measured.json) at 65a22762, including [rollout](../rollout/) |
| Hosted strict `Http11.dll` | `948bacd3` | [Part 1 failed](../#why-did-strict-part-1-stop). [Part 2](https://github.com/davidfowl/wirelab/actions/runs/52970586029/job/164039279181) and [part 3 passed](https://github.com/davidfowl/wirelab/actions/runs/52970586029/job/164039278827). |

## Independent release decision

Codex `candidate_review`, a non-author, reviewed the records at
`e629a157` before part 2 finished and recommended holding RC10. The reviewer verified the C#
[first](../archives.csv) and [repeat](../rebuild/archives.csv) kit archives, 44 manifest
entries each and four reports of 3,908 schedules. Only measurement times
and the manifests covering those reports differed. This was an offline
review. The [earlier independent execution](results.jsonl) covers the
admission and pressure subset.

The reviewer matched both original and four revised load archives.
Only the app DLL and its symbols changed. Codex `root` also checked
all 72 file copies across both build roots of the six revised
[load archives](../resources/archives.csv), including the two incomplete
runs. The binaries matched. The observer revision changed. For subsequent
work select **writer-half-load.zip** (artifact 18345561612) with
[the revised manifest](../resources/writer/measured.json). Use the
[split-host commands](../../../../bench/soak/origin/split/#which-app-should-run-for-rc10)
to select it directly. The default [load record](../load/dotnet.json)
selects the earlier application.

The 17 reader theorem reports rely on the [translation and runtime
assumptions](../reader/#independent-decision). They leave the application
producer outside proof scope. The reviewer confirmed the [accepted
allocation overrun](../resources/#resource-decision-for-the-private-origin)
of 223,817,387 bytes at 100/s. The original limits stand.

Before approval, complete the separate-host service trials, qualify a
fallback pair with the intended supervisor under pressure, and run the
whole native script uninterrupted on one clean host. Review the exact
artifacts and remaining risks again after those results.

## What accounts for the different hashes?

With SDK 11.0.101 Codex `root` reproduced both hashes locally from
`b9923a213f3c5b19a75e137ca252a088fd195573`. The [kit build](../../../../scripts/build-dotnet.sh)
maps compiler paths to `/_/wirelab`. The [hosted rebuild](../../hosted/)
maps both compiler and Source Link roots to the Actions checkout.
The embedded debug path grew from 59 to 82 bytes. The native PE layout,
relocation and debug records differ.

[Compare.cs](Compare.cs) reads both files without loading either assembly.
It checks all method bodies and the CLI metadata. Of 143,684 metadata
bytes, only 91 differed. They belong to the module identifier and the
addresses of 72 static fields. Each address advanced 24 bytes and the
field indices stayed fixed. All 8,344 bytes from the first field through
the end of its section matched. Codex `candidate_review` independently
parsed the PE and metadata tables and counted 93,716 bytes of IL in 1,527
bodies. Another 66 method definitions have no body in the file.

Five separate one-byte changes failed at the method, static data,
metadata, field offset and whole-file checks respectively. The last
check pins both SHA-256 digests. This comparison leaves reflection,
JIT behavior, runtime scheduling and the application outside its scope.

## Which file should we expect on Azure?

The [guest](../../../../scripts/azure/verify.sh) checks out RC10 in
`/srv/wirelab-check/repo`. With SDK 11.0.101 this gives a 72-byte
embedded debug path. The predicted SHA-256 values are

| Guest-path output | SHA-256 |
|---|---|
| Http11.dll | `72228ae8479d7a52a918cd1347f6725b97b4d38172249e11d8bd317c92a42dab` |
| Http11.pdb | `83b2d503c7a196c436226a4048202acd66804f750bf856fac4d1ff98ae9dd872` |

Codex `root` and `rc10_strict_review` independently mapped the checkout
to this path. Against the measured library, 89 metadata bytes changed.
The same 72 addresses advanced **eight** bytes. The module ID changed.
All method bodies and static bytes still matched. One sparse checkout
omitted `.gitignore` and produced `c802cdeb`. Restoring that file changed
the generated source embedded in the PDB and reproduced both hashes.
The whole-file check caught that difference even when the code matched.

The [preflight](preflight.sh) builds the original adapter and app at
the actual guest path on a clean GitHub runner. It compares their
library copies and checks [both archived writer builds](guest.py)
against the frozen manifest. It never runs the archived app. It omits
source regeneration and native tests. A paid run must still preserve
its own library and result, including on a late test failure.

From the controller checkout, set `results` to the collected guest results
directory and `writer` to the original ZIP for artifact 18345561612.
After checking the result receipt, repeat the comparison on the file
from that run.

```sh
source env.sh
(cd "$results" && sha256sum --check strict.sha256)
python3 -B -m evidence.server_build.b9923a21.review.guest "$writer" "$results/Http11.dll"
```

The [comparison](Compare.cs) requires `--azure` for this exact pair.
Both cross-checks rejected the other build at the field offsets. Single
byte changes to the method and PE header failed the method and file
checks respectively. Stop on any new identity. Preserve the file and
investigate the build before crediting the run.

## Repeat the comparison

Use the [verified kit](../dotnet.json) copy of `Http11.dll` and a fresh
checkout of RC10. From the repository containing this review, set
`KIT_DLL` to the path of that file and `WORK` to an empty directory.
The [hosted helper](../../hosted/rebuild.py) checks out the pinned source
and builds the original app to obtain the strict job's library.

```sh
source env.sh
export KIT_DLL WORK
python3 -B - <<'PY'
import os
from pathlib import Path
from subprocess import run
from evidence.server_build.hosted.rebuild import rebuild

revision = "b9923a213f3c5b19a75e137ca252a088fd195573"
_, strict = rebuild(Path(os.environ["WORK"]).resolve() / "source", revision, "dotnet", "both")
run(["dotnet", "run", "--file", "evidence/server_build/b9923a21/review/Compare.cs",
     "--", os.environ["KIT_DLL"], strict], check=True)
PY
```

The two pinned files produced this output.

```text
1527 method bodies, 72 field addresses shifted by 24, 8344 static bytes
```
