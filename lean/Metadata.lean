import Chunks
namespace Metadata
open Chunks

-- Each item is a size line without CRLF paired with its payload.
-- The last size line is separate. Trailer fields have their own budget.
abbrev Block := Bytes × Bytes

-- Field bytes exclude their CRLF. The final blank line is present even
-- when fields is empty and belongs to both limits, once on the wire.
def wire (xs : List Block) (last tail : Bytes) (fields : List Bytes := []) : Bytes :=
  match xs with
  | [] => last ++ [13,10] ++ fields.flatMap (fun f => f ++ [13,10]) ++ [13,10] ++ tail
  | (line,data) :: more =>
    line ++ [13,10] ++ data ++ [13,10] ++ wire more last tail fields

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

-- RFC 9112 §7.1.2. Count each field and its CRLF only against the
-- trailer budget. This states byte accounting for already classified lines.
theorem exactWithTrailers (xs : List Block) (last tail : Bytes) (fields : List Bytes)
    (budget rest sectionLimit : Nat) :
    let trailers := fields.flatMap (fun f => f ++ [13,10])
    consume budget xs last = some rest ∧ trailers.length + 2 ≤ sectionLimit ↔
    (wire xs last tail fields).length + rest =
      budget + (xs.flatMap Prod.snd).length + tail.length +
        (fields.map List.length).sum + 2 * fields.length ∧
    (fields.map List.length).sum + 2 * fields.length + 2 ≤ sectionLimit := by
  have charge : (fields.flatMap (fun f => f ++ [13,10])).length =
      (fields.map List.length).sum + 2 * fields.length := by
    induction fields with
    | nil => rfl
    | cons f fs ih =>
      simp only [List.flatMap_cons,List.length_append,List.length_cons,List.length_nil,
        List.map_cons,List.sum_cons,ih]
      omega
  have size : (wire xs last tail fields).length =
      (wire xs last tail).length + (fields.map List.length).sum + 2 * fields.length := by
    induction xs with
    | nil => simp [wire,charge]; omega
    | cons item xs ih =>
      obtain ⟨line,data⟩ := item
      simp only [wire,List.length_append,ih]
      omega
  dsimp only
  rw [exact xs last tail budget rest, charge, size]
  omega

theorem atLimit (line : Bytes) : debit (line.length + 4) line = some 0 := by
  simp [debit]

theorem short (line : Bytes) : debit (line.length + 3) line = none := by
  simp [debit]

end Metadata
#print axioms Metadata.exact
#print axioms Metadata.exactWithTrailers
