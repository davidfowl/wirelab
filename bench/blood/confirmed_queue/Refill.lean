import Std

namespace Refill

-- Nanoseconds since the earliest connect on one nonwrapping clock.
-- k announced replies have already freed their places. The remaining
-- 8 - k decisions are numbered 0 through 7 - k. Charge late first
-- confirmation, refill and resampling delays, and verification of the
-- last outstanding reply (including any earlier client still waiting).
def upper (k overhead : Nat) : Nat :=
  650000000 + (7 - k) * 50000000 + overhead

def spent (first : Nat) (extra : Nat → Nat) : Nat → Nat
  | 0 => first
  | i + 1 => spent first extra i + extra i

structure Schedule (k : Nat) where
  partialTurn : 1 ≤ k ∧ k ≤ 7
  decision : Nat → Nat
  verified : Nat
  first : Nat
  extra : Nat → Nat
  finish : Nat
  start : decision 0 ≤ 650000000 + first
  next : ∀ i, i < 7 - k → decision (i + 1) ≤ decision i + 50000000 + extra i
  endTime : verified ≤ decision (7 - k) + finish

variable {k : Nat}

def Schedule.overhead (s : Schedule k) : Nat :=
  spent s.first s.extra (7 - k) + s.finish

theorem completeBy (s : Schedule k) : s.verified ≤ upper k s.overhead := by
  have steps (n : Nat) (within : n ≤ 7 - k) :
      s.decision n ≤ 650000000 + n * 50000000 + spent s.first s.extra n := by
    induction n with
    | zero => simpa [spent] using s.start
    | succ i ih =>
      have prev := ih (by omega)
      have step := s.next i within
      rw [Nat.succ_mul, spent]
      omega
  exact Nat.le_trans s.endTime (by
    unfold upper Schedule.overhead
    rw [← Nat.add_assoc]
    exact Nat.add_le_add_right (steps _ (by omega)) _)

theorem budget (h : 1 ≤ k ∧ k ≤ 7) (overhead : Nat) :
    upper k overhead < 1000000000 ↔ overhead < k * 50000000 := by
  unfold upper
  omega

theorem timely (s : Schedule k) (small : s.overhead < k * 50000000) :
    s.verified < 1000000000 :=
  Nat.lt_of_le_of_lt (completeBy s) ((budget s.partialTurn _).mpr small)

-- A schedule spending all the slack on final verification can miss
-- at equality. This witness concerns the model only.
theorem equalityCanMiss (h : 1 ≤ k ∧ k ≤ 7) :
    ∃ s : Schedule k, s.overhead = k * 50000000 ∧ s.verified = 1000000000 := by
  let s : Schedule k := {
    partialTurn := h
    decision := fun i => 650000000 + i * 50000000
    verified := 1000000000
    first := 0
    extra := fun _ => 0
    finish := k * 50000000
    start := by simp
    next := by intro i _; omega
    endTime := by omega }
  have zero (n : Nat) : spent 0 (fun _ => 0) n = 0 := by
    induction n <;> simp_all [spent]
  exact ⟨s, by simp [s, Schedule.overhead, zero], rfl⟩

end Refill

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [k, overhead] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected handover count and total overhead in ns")
    unless 1 ≤ k && k ≤ 7 do throw (IO.userError "expected 1–7 handovers")
    let limit := Refill.upper k overhead
    IO.println s!"{limit} {decide (limit < 1000000000)}"
