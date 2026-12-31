[Server RC6](../) / [Rebuild #495](https://github.com/davidfowl/wirelab/issues/495)

# Did fresh runners build the same servers?

**Yes. All 78 file copies matched byte for byte across runs.**
The [first build](https://github.com/davidfowl/wirelab/actions/runs/52852305253)
compared two directories on one Ubuntu 24.04 runner per language.
The [rebuild](https://github.com/davidfowl/wirelab/actions/runs/52862934752)
started fresh jobs after the first records reached main. Each job
checked its two new builds against those records. Both runs passed on
attempt one at [RC6](https://github.com/davidfowl/wirelab/tree/1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7).

| Rebuilt server | Kit files per directory | Load files per directory | Matching copies across both directories | Schedules per directory |
|---|---:|---:|---:|---:|
| [C#](https://github.com/davidfowl/wirelab/actions/runs/52862934752/job/163648788895) | 21 | 6 | 54/54 | 3,908 |
| [Blood](https://github.com/davidfowl/wirelab/actions/runs/52862934752/job/163648788948) | 3 | 1 | 8/8 | 3,908 |
| [Native Rattle](https://github.com/davidfowl/wirelab/actions/runs/52862934752/job/163648788608) | 6 | 2 | 16/16 | 3,908 |

Each copy counts once at its path, including the .NET library beside
each application, symbols, runtime files and separate Rattle verdicts.
The kits contain the example, store and library checks. The load ZIPs
add the mixed workload. The [fourth job](https://github.com/davidfowl/wirelab/actions/runs/52862934752/job/163672700443)
downloaded these programs, passed all 18 direct pairings and checked
the compiled C# writer with Lean. All nine upload checkpoints passed
per first adapter. These repeat the original tests on new builds.

Codex reviewer `rc5_pin_review` independently read all 20 ZIPs,
checked the GitHub digests, repeated the file comparison and validated
the reports. The reviewer ran no downloaded programs. Both runs used
the same CI procedure, with no third build by the reviewer.

## What changed?

The workflow checkout moved from [494f985d](https://github.com/davidfowl/wirelab/tree/494f985dfe733d4949db26b5a792868be360a68f)
to [7fc59ee3](https://github.com/davidfowl/wirelab/tree/7fc59ee3b1aca6a9916e413bd861de8f7be257e8).
The release workflow, build scripts and selected server sources stayed
the same. The load reports identify the new workflow revision. The C#
and Blood runners had different installed package lists across runs.
Rattle's lists matched.

The six conformance reports differed in timing. Blood also delivered
2,506,752 bytes to the third reader in the second directory where the
first run delivered 2,539,520. The [shutdown check](https://github.com/davidfowl/wirelab/blob/1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7/conformance/shutdown.py#L36-L59)
requires a nonempty, correct prefix shorter than the whole response
when the grace period expires. Both met that rule. The application binaries matched.

## Check the result offline

Use the [first manifest](../archives.csv) and [second manifest](archives.csv)
to download the ten build ZIPs from each run. Check the IDs and digests
against GitHub. Keep each run in its own directory using the names in
the manifests. The first manifest also contains the three earlier
strict ZIPs. They are outside this comparison.

Use the [candidate reader](../../#what-should-a-reviewer-download)
and [load reader](../../#check-a-load-zip-offline) on each run with
its own workflow revision. Both candidate JSON files must match the
published record for that language. Compare the load JSON after
checking its workflow revision. Compare the actual files as follows
from a checkout containing the evidence.

```sh
python3 -B - "$first" "$second" <<'PY'
import csv
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile
from evidence.server_build import check, download, soak

records = Path("evidence/server_build/1b9c934e")
roots = [Path(arg) for arg in sys.argv[1:]]
for root, manifest in zip(roots, [records, records / "rebuild"], strict=True):
    with (manifest / "archives.csv").open() as stream:
        for row in csv.DictReader(stream):
            if row["name"].startswith("verify-"):
                continue
            path = root / row["name"]
            if sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError(path)

for lang in check.NAMES:
    count = 0
    kit = [path for path in download.layout(lang) if path != "server-report.json"]
    for group, folder, paths in (("candidate", "", kit), ("load", "apps/", soak.paths(lang))):
        name = f"{group}-{lang}.zip"
        with ZipFile(roots[0] / name) as first, ZipFile(roots[1] / name) as second:
            for prefix in ("", "longer-right/"):
                for path in paths:
                    key = folder + prefix + str(path)
                    if first.read(key) != second.read(key):
                        raise ValueError(key)
                    count += 1
    print(lang, count)
PY
```

This comparison covers the hosted Ubuntu 24.04 build. It leaves a single uninterrupted verification,
review of the trust assumptions and the release decision with
[#11](https://github.com/davidfowl/wirelab/issues/11).
