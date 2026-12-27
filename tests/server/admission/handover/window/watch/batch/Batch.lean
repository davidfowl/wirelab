import Std

namespace Batch

-- Count ordinary eligible peers once, before the 600 ms veto. Newly
-- accepted peers do not join this cohort. There are enough candidates
-- for the full budget only if later checks keep succeeding.
def cap (limit eligible : Nat) :=
  if eligible = 0 then 0 else min limit (max 1 (eligible / 8))

theorem capacity (limit e : Nat) : cap limit e ≤ e ∧ cap limit e ≤ limit := by
  unfold cap
  split <;> omega

-- One turn, indexed by full, remaining budget, waiting peers and closures.
-- No arrivals, cancellations, other accepts or other changes to occupancy.
-- Each close needs fresh evidence of a waiting peer. Only accepting one
-- restores full occupancy. A veto or failed accept may end the turn.
-- A readiness rescue spends one attempt without vacating a slot.
-- Greedy replay assumes all candidates survive these checks.
inductive Turn (greedy : Bool) : Bool → Nat → Nat → Nat → Prop where
  | stop : greedy = false → Turn greedy full r q 0
  | done : r = 0 ∨ q = 0 → Turn greedy true r q 0
  | rescue : greedy = false → Turn greedy true r (q+1) n → Turn greedy true (r+1) (q+1) n
  | close : Turn greedy false r (q+1) n → Turn greedy true (r+1) (q+1) (n+1)
  | accept : Turn greedy true r q n → Turn greedy false r (q+1) n

-- A vacancy reserves one queued client before any further closure.
theorem bound (t : Turn greedy full r q n) :
    n ≤ min r (if full then q else q - 1) := by
  induction t <;> simp_all <;> omega

theorem fromFull (t : Turn greedy true (cap limit e) q n) : n ≤ min (cap limit e) q :=
  bound t

theorem exactCount (t : Turn true full r q n) :
    n = min r (if full then q else q - 1) := by
  induction t <;> simp_all <;> omega

-- Existence rules out a vacuous exact count even when the queue is short.
theorem replay (r q n : Nat) : Turn true true r q n ↔ n = min r q := by
  constructor
  · intro t
    exact exactCount t
  · rintro rfl
    induction r generalizing q with
    | zero => simpa using (Turn.done (greedy := true) (q := q) (.inl rfl))
    | succ r ih =>
      cases q with
      | zero => exact .done (.inr rfl)
      | succ q =>
        have step : min (r+1) (q+1) = min r q + 1 := by omega
        rw [step]
        exact .close (.accept (ih q))

def check (limit : Nat) : List Nat → IO Unit
  | [] => pure ()
  | e :: q :: n :: rest => do
    let expected := min (cap limit e) q
    unless n = expected do
      throw (IO.userError s!"eligible {e}, waiting {q}, closed {n}, expected {expected}")
    IO.println s!"{cap limit e} {expected}"
    check limit rest
  | _ => throw (IO.userError "expected triples of eligible waiting closed")

end Batch

def main (args : List String) : IO Unit := do
  let some counts := args.mapM String.toNat? | throw (IO.userError "expected natural numbers")
  let limit :: e :: q :: n :: rest := counts | throw (IO.userError "expected limit eligible waiting closed")
  Batch.check limit (e :: q :: n :: rest)
