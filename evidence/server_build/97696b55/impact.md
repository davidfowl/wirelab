# What carries forward from RC6?

**The HTTP library sources and conformance inputs match. The binaries changed.**
On 31 December 2026 Codex reviewer `rc8_acceptance` checked the original
[RC6 run](https://github.com/davidfowl/wirelab/actions/runs/52852305253)
and [RC8 run](https://github.com/davidfowl/wirelab/actions/runs/52919282576)
for C# and Blood. This review covered records and archives offline.
The live profile driver and this review share an author. No independent
live rerun or proof sign-off is implied.

## What stayed the same?

The Git trees match for C# (`e71a3bfe6e17`), Blood (`e68f04cbbe12`),
Rattle's library (`a9b5bd2258f9`) and all 60 conformance files
(`1ce9eb16c5cc`). The [RFC audit](../../RFC9112.md), public regression
catalog, Lean, TLC and Rattle proof inputs also match. Carry forward
the requirement mapping and proof scope. The Vigil scenarios, duplex
observer, verification script and all three load hosts changed.
Use RC8 results for them and for links to compiled code.

The build pins still select .NET SDK 11.0.101, Blood 0.0.19
(compiler SHA-256 starts `64eca06f`), Lean 4.19.0 and Rattle
`3237c149` (compiler `f33002fb`). The release workflow matches.
The hosted package lists differ in both languages.

| Compared across revisions | C# | Blood |
|---|---:|---:|
| Unchanged inputs to the kit build | 218/218 | 261/262 |
| Equal kit digests by manifest key | 7/15 | 0/3 |
| Equal load digests by manifest key | 2/6 | 0/1 |
| RC8 waiter from dial, left / longer-right | 279.81 / 307.63 ms | 254.86 / 253.81 ms |

Only the C# JSON files match. The DLLs embed the revision and the
PDBs changed. Blood's archive includes the changed load host. The
review did not establish why all three Blood kit binaries changed.
Both copies within each build match. Keep earlier timings, failures,
pairings and proxy observations attached to their original builds.

## What did the records establish?

All 12 candidate, limits and load ZIPs matched GitHub artifact IDs,
sizes and SHA-256 digests. All eight build reports agreed on 20 input
hashes, six server profiles and two probes. Each recorded 3,908 passing
schedules. These counts exclude untested client modes.

The four RC8 profiles each recorded ten uploads, ten successor GETs
and one download on one downstream connection. Each had 21 matching
nginx attempts, 22 completions including the credit query, and 66
completions on the separate waiter run. All recovered 32 MiB of credit.
The two forward and two rollback reports passed replay with 112
uploads apiece. The checks leave sustained progress, the original
C# waiter miss and Blood teardown open. They cannot substitute for
the full pair matrix, strict verification or an approved fallback.

## Recheck the comparison

From the repository root, the first diff must be empty. The second
shows only the Rattle load host.

```sh
old=1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7
new=97696b5577fd0298012d3521e4e7ba100a55830c
git diff --exit-code "$old" "$new" -- conformance examples lean tla verification \
  dafny antt vigil tests/library/cve_public.py evidence/CVE-MATRIX.md \
  evidence/RFC9112.md scripts/setup-*.sh scripts/ci/tools.sh scripts/build-dotnet.sh \
  .github/workflows/release-build.yml
git diff --name-only "$old" "$new" -- src
python3 -B - "$old" "$new" <<'PY'
import sys
from evidence.server_build import check
for lang in ('dotnet', 'blood'):
    a, b = [check.inputs(check.archive(lang, r)) for r in sys.argv[1:]]
    print(lang, len(a), [k for k in a.keys() | b.keys() if a.get(k) != b.get(k)])
PY
```

Use the [RC6](../1b9c934e/archives.csv) and [RC8](archives.csv)
digests with [download.verify](../download.py), [limits.validate](../limits.py)
and [trial.selected](../trial.py) for each root. Compare the checked
inputs with the [profiles](profile/). Replay both version orders with
[edge](../edge.py) using `--reload --drain --replay`.
