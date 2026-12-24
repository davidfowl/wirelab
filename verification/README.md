# Implementation verification

Start with [prove.sh](prove.sh). Run `bash verification/prove.sh` at the repository root in the [provisioned workspace](../docs/guide.md#toolchains).

The [inspector](inspect) reads .NET method bodies. The Python extractors check instruction patterns and export selected inputs to [Lean](../lean). [Blood IR templates](ir) describe supported LLVM fragments. [grant_contract.py](grant_contract.py) translates selected Rattle clauses.

For [buffered responses](../spec/OUTBOUND.md), run `python evidence/check-outbound.py`. The [extractor](outbound.py) translates native clauses for the body plan, field capacity and line width, checks the Blood helpers against their LLVM templates and exports the .NET method bytes. Lean checks [plan agreement](../lean/OutboundIL.lean), [line width](../lean/ResponseField.lean) and [ordered fields through the next response](../lean/ResponseHead.lean). The command checks a weakened contract, changes each of the three compiled decisions in CIL and Blood IR, then checks model changes to decimal rendering and field order.

The [evidence guide](../evidence) describes the checks, deliberate mutations and assumptions. The executable HTTP implementations are in [src](../src).
