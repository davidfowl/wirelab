import Reuse

namespace Reuse

-- One full-size wave with the same assumptions as Reuse.lean. Count hits
-- from zero for this wave. The indices are total checkouts, outstanding
-- bodies, and pool counters. Only a checked-out body can return.
inductive Trace (cap initial peak : Nat) : Nat → Nat → Counts → Prop
  | start : Trace cap initial peak 0 0 ⟨initial, 0⟩
  | checkout {n live s} : Trace cap initial peak n live s → live < peak →
      Trace cap initial peak (n + 1) (live + 1) (take s)
  | park {n live s} : Trace cap initial peak n (live + 1) s →
      Trace cap initial peak n live (give cap s)

-- Each miss adds a vector. Only a return to a full pool discards one.
-- Once this happens, at least cap vectors remain live or idle together.
def accounting (cap initial peak n live : Nat) (s : Counts) : Prop :=
  live ≤ n ∧ s.idle ≤ cap ∧ s.hits ≤ n ∧ min initial n ≤ s.hits ∧
  (initial = 0 → 0 < n → s.hits < n) ∧
  initial ≤ s.idle + live ∧ s.idle + live ≤ max initial peak ∧
  s.idle + live + s.hits ≤ initial + n ∧
  (cap ≤ s.idle + live ∨ s.idle + live + s.hits = initial + n)

variable {cap initial peak n live : Nat} {s : Counts}

theorem prefixBounds (fits : initial ≤ cap) (t : Trace cap initial peak n live s) :
    accounting cap initial peak n live s := by
  induction t with
  | start => simp [accounting, fits, Nat.le_max_left]
  | checkout _ room ih =>
    simp only [accounting, take] at ih ⊢
    split <;> (try simp only) <;> omega
  | park _ ih =>
    simp only [accounting, give] at ih ⊢
    split <;> (try simp only) <;> omega

-- Zero outstanding means n returns, in any legal order.
theorem balanced (fits : initial ≤ cap) (t : Trace cap initial peak n 0 s) :
    s.idle = min cap (initial + n - s.hits) ∧ min initial n ≤ s.hits := by
  have h := prefixBounds fits t
  unfold accounting at h
  omega

#print axioms prefixBounds
#print axioms balanced
end Reuse
