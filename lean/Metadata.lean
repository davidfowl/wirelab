import Chunks
namespace Metadata
open Chunks

-- Each item is a size line without CRLF paired with its payload.
-- The last size line is separate. Trailer fields have their own budget.
abbrev Block := Bytes × Bytes

def wire : List Block → Bytes → Bytes → Bytes
  | [], last, tail => last ++ [13,10,13,10] ++ tail
  | (line,data) :: xs, last, tail =>
    line ++ [13,10] ++ data ++ [13,10] ++ wire xs last tail

def debit (left : Nat) (line : Bytes) : Option Nat :=
  if line.length + 4 ≤ left then some (left - (line.length + 4)) else none

def consume : Nat → List Block → Bytes → Option Nat
  | left, [], last => debit left last
  | left, (line,_) :: xs, last =>
    (debit left line).bind (fun next => consume next xs last)

theorem exact (xs : List Block) (last tail : Bytes) (budget rest : Nat) :
    consume budget xs last = some rest ↔
    (wire xs last tail).length + rest =
      budget + (xs.flatMap Prod.snd).length + tail.length := by
  induction xs generalizing budget with
  | nil =>
    simp [consume,debit,wire]
    omega
  | cons item xs ih =>
    obtain ⟨line,data⟩ := item
    simp only [consume,debit,wire,List.flatMap_cons,List.length_append]
    split
    · change consume _ xs last = some rest ↔ _
      rw [ih]
      simp only [List.length_cons,List.length_nil]
      omega
    · have lower : (xs.flatMap Prod.snd).length + tail.length ≤ (wire xs last tail).length := by
        clear ih
        induction xs with
        | nil => simp [wire]; omega
        | cons x xs h =>
          obtain ⟨a,b⟩ := x
          simp only [wire,List.flatMap_cons,List.length_append,List.length_cons,List.length_nil]
          omega
      change (none : Option Nat) = some rest ↔ _
      simp only [Option.bind_none,reduceCtorEq, false_iff,List.length_cons,List.length_nil]
      omega

theorem atLimit (line : Bytes) : debit (line.length + 4) line = some 0 := by
  simp [debit]

theorem short (line : Bytes) : debit (line.length + 3) line = none := by
  simp [debit]

end Metadata
#print axioms Metadata.exact
