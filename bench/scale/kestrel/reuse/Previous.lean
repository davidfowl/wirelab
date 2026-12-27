import Std

namespace Previous

-- Bytes denote exact ASCII codes, after existing input checks and trimming.
abbrev Text := List Nat
abbrev Slot := Option Text

def remember (raw : Text) : Slot :=
  if raw.length ≤ 64 then some raw else none

def choose (prior : Slot) (raw : Text) : Text × Slot × Bool :=
  match prior with
  | some old => if old = raw then (old, prior, true) else (raw, remember raw, false)
  | none => (raw, remember raw, false)

def bounded (slot : Slot) := ∀ t, slot = some t → t.length ≤ 64

theorem limit (t : Text) : bounded (remember t) := by
  unfold remember
  split <;> simp_all [bounded]

theorem deliver (p : Slot) (raw : Text) (h : bounded p) :
    (choose p raw).1 = raw ∧ (choose p raw).2.1 = remember raw := by
  cases p with
  | none => simp [choose]
  | some old =>
    by_cases eq : old = raw
    · subst old
      have small := h raw rfl
      simp [choose, remember, small]
    · simp [choose, eq]

theorem step (p : Slot) (raw : Text) (h : bounded p) :
    bounded (choose p raw).2.1 := by
  rw [(deliver p raw h).2]
  exact limit raw

-- Fixed inputs alone do not distinguish length equality from text equality.
example : [65].length = [97].length ∧ ([65] : Text) ≠ [97] := by decide

end Previous

open Previous

def main (args : List String) : IO Unit := do
  let xs := args.map fun s => s.toList.map Char.toNat
  for prior in none :: xs.map remember do
    for raw in xs do
      let (result, kept, hit) := choose prior raw
      IO.println s!"{String.mk (result.map Char.ofNat)} {if kept.isSome then 1 else 0} {if hit then 1 else 0}"
