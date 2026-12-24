# Implementation verification

Start with [prove.sh](prove.sh). Run `bash verification/prove.sh` at the repository root in the [provisioned workspace](../docs/guide.md#toolchains).

The [inspector](inspect) reads .NET method bodies. The Python extractors check instruction patterns and export selected inputs to [Lean](../lean). [Blood IR templates](ir) describe supported LLVM fragments. [grant_contract.py](grant_contract.py) translates selected Rattle clauses.

For [buffered responses](../spec/OUTBOUND.md), run `python evidence/check-outbound.py`. The [extractor](outbound.py) translates the native writer clauses, checks the Blood helper against its LLVM template and exports the .NET method bytes. [Lean](../lean/OutboundIL.lean) checks agreement and the position of the next response. The command also runs the weakened contract and two compiled-code controls.

The [evidence guide](../evidence) describes the checks, deliberate mutations and assumptions. The executable HTTP implementations are in [src](../src).
