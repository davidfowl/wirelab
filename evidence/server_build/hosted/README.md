# Can we rebuild what ran on GitHub?

On 28 December 2026 a Debian 13 x64 machine reproduced **both .NET 11
assemblies in all three Ubuntu 24.04 x64 runs**. The Blood compiler
matched the hosted compiler byte for byte, but its output differed in
all three runs.

| GitHub Actions run | Source | Probe.dll and Http11.dll | Blood soak |
|---|---|---|---|
| [51909024818](https://github.com/davidfowl/wirelab/actions/runs/51909024818) | `02bb13d4` | Both match | Differs |
| [52050410983](https://github.com/davidfowl/wirelab/actions/runs/52050410983) | `47697598` | Both match | Differs |
| [52216933089](https://github.com/davidfowl/wirelab/actions/runs/52216933089) | `d90d202e` | Both match | Differs |

The [workflow](https://github.com/davidfowl/wirelab/blob/d90d202e51609b3b17d9180e440b580c97b0f641/.github/workflows/nightly-soak.yml)
printed SHA-256 digests before starting mixed traffic. [jobs.json](jobs.json)
preserves those digests, job IDs and full commits. The [run history](https://github.com/davidfowl/wirelab/blob/soak-history/history.csv)
records 20 completed periods per job. We rely on the jobs to run the
files they measured. The rebuild starts no traffic.

## Repeat the comparison

Use a Git clone containing all three commits and the [project tools](../../../scripts/setup-toolchains.sh).
The [runner](rebuild.py) creates a temporary local clone for each commit.
Only Git objects and installed tools and packages are shared. A digest
difference prints `DIFFER` with the observed digest and exits 1 after
checking all revisions.

### C# needs two paths to agree

Use SDK 11.0.101. The first command matched six files in each of two
fresh locations. Both controls built successfully and matched zero of six.

```sh
source env.sh
python3 -B evidence/server_build/hosted/rebuild.py dotnet
python3 -B evidence/server_build/hosted/rebuild.py dotnet --mapping compiler
python3 -B evidence/server_build/hosted/rebuild.py dotnet --mapping none
```

The compiler's `PathMap` changes document paths. At `d90d202e` the
generated `Probe.sourcelink.json` still contained the local checkout
prefix. [Hosted.targets](Hosted.targets) also maps the Git source root
for Source Link. Both use the standard Actions checkout prefix during
compilation. We hash the original output directly. This checks the
two DLLs only. It leaves the apphost, runtime and deployment files open.

### Blood also depends on native build settings

Use Blood 0.0.19 with Clang and LLD 19 on PATH. Both commands below
returned 1. Each cell shows the first 16 digits of the SHA-256 digest.

```sh
source env.sh
unset BLOOD_DB BLOOD_STORE_BRANCH BLOOD_OBJ_CACHE BLOOD_CC BLOOD_LD
export PATH="$(dirname "$(realpath "$(command -v clang-19)")"):$PATH"
python3 -B evidence/server_build/hosted/rebuild.py blood
BLOOD_CC="$(command -v clang-19)" BLOOD_LD=lld python3 -B evidence/server_build/hosted/rebuild.py blood
```

| Source | Ubuntu job | Debian defaults | Debian explicit compiler and linker |
|---|---|---|---|
| `02bb13d4` | `e693c6c51bf41566` | `c16a136f3ca963a0` | `4d2d3dba37732e63` |
| `47697598` | `03fa3bc27916d84a` | `8b15e2d01f6194b9` | `ff507e9893bbf2eb` |
| `d90d202e` | `4ecee02ed4777836` | `b39023e85aab30c9` | `329346d034e05f26` |

The explicit settings gave identical files in two local checkout
locations. At `d90d202e`, setting only `BLOOD_CC` reproduced the explicit
result. Setting only `BLOOD_LD` reproduced the default result. Both
executables identified Debian LLD 19.1.7 in their ELF comments.

The Ubuntu jobs installed Clang and LLD 19.1.1. We lack the full native
invocation on that host. This isolates a local input, but leaves the
cross-machine difference unexplained.

We have since found [what it follows](../819e2e5d/other-hosts.md#why-does-blood-differ):
the LLVM library Blood finds, the newest GCC and the Clang release. env.sh now
fixes the first two.

These are historical [soak adapters](../../../bench/soak/). The hosted
jobs omitted Rattle. The [three-language server suite](../) uses different
programs. [Release review](https://github.com/davidfowl/wirelab/issues/11)
still needs a single candidate with every distributed artifact checked.
