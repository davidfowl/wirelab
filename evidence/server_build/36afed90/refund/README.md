[RC3](../) / [Shared upload admission #458](https://github.com/davidfowl/wirelab/issues/458)

# What happens when one of two upload owners stops?

All three servers gave back exactly the listener's share. We ran each
row once per archived adapter over private loopback. In each run both
peers received 100 Continue before sending content. After stop the
listener's peer saw EOF. The other host kept its reservation.

| Listener + other host | Free after stop | Refused with 503 | Granted with 100 |
|---|---:|---|---|
| 2 + 2 | 2 | 3 bytes and chunked | 2 bytes |
| 1 + 3 | 1 | 3 bytes, chunked and 2 bytes | 1 byte |

The chunked request costs the configured maximum of three bytes. Refusals
left the balance unchanged. The exact fit took it to zero. That request
and then the surviving upload each finished with 200, `ok` and EOF.
All four bytes were available again. See [C#](dotnet.json), [Blood](blood.json)
and [native Rattle](rattle.json) for the ordered observations and SHA-256s.

[Lean](../../../../tests/server/admission/shared_refund/Residual.lean)
shows why refusal one byte above a successful grant identifies the
balance under unchanged ownership. Both missing-owner controls failed.
[Vigil](../../../../spec/vigil/shared_refund.vigil) explored 31 and 33
states respectively. Both schedules caught all three altered policies.
The [trace check](../../../../spec/vigil/check.py) requires exact order
as well as the properties. An extra byte, a missing byte, a wrong grant
and swapped refusals all fail replay. The [earlier native controls](../../../../tests/server/admission/shared_refund/)
are separate experiments on other builds. This check covers logical
credit. It cannot establish a resident memory ceiling, general scheduling
fairness or how quickly a cancelled handler will finish.

## Replay without opening sockets

Run from the checkout containing these records with Vigil built and
Lean 4.19 available. The check compares hashes to the RC3 manifests.
It cannot independently authenticate a recording.

```bash
source env.sh
python3 -B -m unittest tests.server.admission.shared_refund.test_run
python3 -B -m tests.server.admission.shared_refund.proof
vigil/bin/vigil check spec/vigil/shared_refund.vigil
vigil/bin/vigil mutants spec/vigil/shared_refund.vigil
python3 -B -c 'from spec.vigil.check import shared_refund; shared_refund()'
```

## Capture on the archived programs

Use the [same candidate layout](../interop/#reproduce-on-the-same-files)
with the first outputs from 36afed90. Only the library adapters run here.
Set `current` to the absolute path of the checkout containing this page.
In the candidate checkout update only the probe driver. The revised
driver selects seven ports for C# and records both assemblies. The
Rattle verdict must be a separate matching file.

```bash
set -eu
source env.sh
export DOTNET_PROCESSOR_COUNT=2
unset PYTHONOPTIMIZE PYTHONPATH
dir=tests/server/admission/shared_refund
cp "$current/$dir/run.py" "$dir/run.py"
record="$current/evidence/server_build/36afed90"
out=$(mktemp -d)
sha256sum --quiet -c "$record/interop/SHA256SUMS"
capture() {
    python3 -B tools/netns.py python3 -Bu -m tests.server.admission.shared_refund.run "$1" --keep "$out/$2.json"
    sha256sum --quiet -c "$record/interop/SHA256SUMS"
    diff <(python3 -m json.tool "$record/refund/$2.json") <(python3 -m json.tool "$out/$2.json")
}
capture '.NET 11' dotnet
capture Blood blood
capture 'Native Rattle' rattle
```
