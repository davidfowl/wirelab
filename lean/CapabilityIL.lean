import Admission
import Capability
import CapabilityBytes

namespace CapabilityIL
open Codings Admission

def lookup (mode : Nat) (unsupported : Bool) :=
  Selector.execute CapabilityBytes.code CapabilityBytes.token CapabilityBytes.table
    mode unsupported.toNat 0

theorem stepCorrect (m : Wire.Mode) (u : Bool) :
    lookup (Selector.mode m) u = some (Capability.status m u) := by
  cases m <;> cases u <;> rfl

def run (ls : List (List Token)) (cl : Wire.Length) :=
  (compiled ls cl).bind fun m => lookup m (ls.flatten.any (· == .other))

def code : Action → Nat
  | .reject => 400
  | .unsupported => 501
  | .readChunks => 0

theorem agreement (ls : List (List Token)) (cl : Wire.Length) :
    run ls cl = some (code (admit ls cl)) := by
  unfold run admit compiled
  rw [CodingIL.compiledSpec,← ordered,Option.some_bind,Observed.selectorCorrect,Option.some_bind,
      stepCorrect]
  cases fields ls <;> cases cl <;> cases ls.flatten.any (· == .other) <;> rfl

theorem success (ls : List (List Token)) (cl : Wire.Length) :
    run ls cl = some 0 ↔ cl = .absent ∧ ls.flatten = [.chunk] := by
  rw [agreement,← readIff]
  cases admit ls cl <;> decide

theorem unsupported (ls : List (List Token)) (cl : Wire.Length) :
    run ls cl = some 501 ↔ usable ls cl ∧ Token.other ∈ ls.flatten := by
  rw [agreement,← unsupportedIff]
  cases admit ls cl <;> decide

theorem malformed (ls : List (List Token)) (cl : Wire.Length) :
    run ls cl = some 400 ↔ ¬usable ls cl := by
  rw [agreement,← rejectIff]
  cases admit ls cl <;> decide

end CapabilityIL
#print axioms CapabilityIL.success
#print axioms CapabilityIL.unsupported
#print axioms CapabilityIL.malformed
