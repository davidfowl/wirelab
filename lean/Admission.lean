import Observed
import CodingIL

namespace Admission
open Codings

inductive Action where
  | reject | unsupported | readChunks
  deriving DecidableEq

-- At least one Transfer-Encoding field was present. An empty combined
-- sequence therefore denotes an invalid value, not an absent field.
def kind : Nat → Wire.Transfer
  | 2 => .chunked
  | 1 | 3 => .other
  | _ => .invalid

def compiled (ls : List (List Token)) (cl : Wire.Length) : Option Nat :=
  (CodingIL.run 0 ls.flatten).bind fun k =>
    Selector.execute Observed.code Observed.token Observed.table
      (Selector.role .request) (Selector.transfer (kind k)) (Selector.length cl)

def usable (ls : List (List Token)) (cl : Wire.Length) : Prop :=
  cl = .absent ∧ ls.flatten.count .chunk = 1 ∧ ls.flatten.getLast? = some .chunk

theorem usableIff (ls : List (List Token)) (cl : Wire.Length) :
    compiled ls cl = some (Selector.mode .chunks) ↔ usable ls cl := by
  rw [compiled,CodingIL.compiledSpec,← ordered,Option.some_bind,Observed.selectorCorrect,
      usable,← chunkIff]
  cases fields ls <;> cases cl <;> decide

def admit (ls : List (List Token)) (cl : Wire.Length) : Action :=
  if compiled ls cl = some (Selector.mode .chunks) then
    if ls.flatten.any (· == .other) then .unsupported else .readChunks
  else .reject

theorem unsupportedIff (ls : List (List Token)) (cl : Wire.Length) :
    admit ls cl = .unsupported ↔ usable ls cl ∧ Token.other ∈ ls.flatten := by
  unfold admit
  split
  · next h => simp [(usableIff _ _).mp h,List.any_eq_true]
  · next h => simp [mt (usableIff _ _).mpr h]

theorem onlyChunk (xs : List Token) (one : xs.count .chunk = 1)
    (noOther : Token.other ∉ xs) : xs = [.chunk] := by
  have size : ∀ ys : List Token, Token.other ∉ ys → ys.count .chunk = ys.length := by
    intro ys
    induction ys with
    | nil => simp
    | cons y ys ih => cases y <;> simp_all
  rw [size xs noOther] at one
  obtain ⟨x,rfl⟩ := List.length_eq_one_iff.mp one
  cases x <;> simp_all

theorem readIff (ls : List (List Token)) (cl : Wire.Length) :
    admit ls cl = .readChunks ↔ cl = .absent ∧ ls.flatten = [.chunk] := by
  unfold admit
  constructor
  · split
    · next h =>
        have ok := (usableIff _ _).mp h
        split
        · simp
        · next hn =>
            have noOther : Token.other ∉ ls.flatten := by
              intro mem
              exact hn (List.any_eq_true.mpr ⟨_,mem,by decide⟩)
            exact fun _ => ⟨ok.1,onlyChunk _ ok.2.1 noOther⟩
    · simp
  · rintro ⟨rfl,h⟩
    have yes := (usableIff ls .absent).mpr (by simp [usable,h])
    simp [yes,h]

theorem rejectIff (ls : List (List Token)) (cl : Wire.Length) :
    admit ls cl = .reject ↔ ¬usable ls cl := by
  unfold admit
  split
  · next h => split <;> simp [(usableIff _ _).mp h]
  · next h => simp [mt (usableIff _ _).mpr h]
end Admission
#print axioms Admission.readIff
#print axioms Admission.unsupportedIff
#print axioms Admission.rejectIff
