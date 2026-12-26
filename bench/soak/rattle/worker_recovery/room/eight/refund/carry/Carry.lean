import Std

namespace Carry

-- One successful atomic update at a time. Only credit and the low bit
-- are shared. A call flag means eligibility in the enabled diagnostic.
def pack (free : Nat) (pending : Bool) := 2 * free + pending.toNat
def marked (raw : Nat) := decide (raw % 2 = 1)

def reserve (raw n : Nat) : Option Nat :=
  if 2 * n ≤ raw then some (raw - 2 * n) else none

def refund (cap raw n : Nat) (full : Bool) : Nat × Bool :=
  if n = 0 then (raw, false) else
    let after := raw + 2 * n
    let due := marked raw || full
    if after / 2 = cap then (2 * cap, due)
    else (pack (after / 2) due, false)

theorem decode (free : Nat) (p : Bool) :
    pack free p / 2 = free ∧ marked (pack free p) = p := by
  cases p <;> simp [pack, marked] <;> omega

-- The bit cannot fund even one additional byte. This also gives a no-op
-- for a zero charge, which the adapter skips before touching the atomic.
theorem funded (free n : Nat) (p : Bool) :
    reserve (pack free p) n =
      if n ≤ free then some (pack (free - n) p) else none := by
  have enough : 2 * n ≤ pack free p ↔ n ≤ free := by
    cases p <;> simp [pack] <;> omega
  simp only [reserve, enough]
  split
  · congr 1
    unfold pack
    omega
  · rfl

theorem zero (cap raw : Nat) (full : Bool) :
    reserve raw 0 = some raw ∧ refund cap raw 0 full = (raw, false) := by
  simp [reserve, refund]

-- For an odd usize::MAX the capacity limit leaves room for an intermediate
-- odd value even when the last refund brings the credit back to capacity.
theorem fits (cap raw n wordMax : Nat) (room : 2 * cap + 1 ≤ wordMax)
    (valid : raw / 2 + n ≤ cap) :
    2 * n ≤ wordMax ∧ raw + 2 * n ≤ wordMax ∧
    ∀ p, pack (raw / 2 + n) p ≤ wordMax := by
  unfold pack
  refine ⟨by omega, by omega, ?_⟩
  intro p
  cases p <;> simp <;> omega

-- Reservation::take rejects n above usize::MAX / 2 before doubling.
-- Such a request would also be unfunded in the unbounded model.
theorem oversized (cap raw n wordMax : Nat) (room : 2 * cap + 1 ≤ wordMax)
    (valid : raw ≤ 2 * cap) (large : wordMax / 2 < n) :
    reserve raw n = none := by
  unfold reserve
  rw [if_neg (by omega)]

-- Match carry.patch's Reservation::drop. Use only the successful old
-- value from fetch_update, with no effect on a retry. The patch sets
-- large for an enabled, successful 4 MiB collection. Without trim every
-- large flag is false, so an initially clear bit can never be set.
theorem update (cap raw n : Nat) (large : Bool) (positive : 0 < n) :
    refund cap raw n large =
      let free := raw / 2 + n
      let pending := decide (free ≠ cap) && (large || marked raw)
      let call := decide (free = cap) && (large || marked raw)
      (pack free pending, call) := by
  have after : (raw + 2 * n) / 2 = raw / 2 + n := by omega
  by_cases done : raw / 2 + n = cap <;>
    simp [refund, Nat.ne_of_gt positive, after, done, pack, Bool.or_comm]

theorem returned (cap free n : Nat) (p full : Bool) (positive : 0 < n) :
    refund cap (pack free p) n full =
      if free + n = cap then (pack cap false, p || full)
      else (pack (free + n) (p || full), false) := by
  rw [update _ _ _ _ positive, (decode free p).1, (decode free p).2]
  by_cases done : free + n = cap <;> simp [done, Bool.or_comm]

-- A trace starts with no outstanding grants. Assume each positive return
-- belongs to one still-live grant and full records successful collection
-- of 4194304 bytes, independent of charge. Zero charges and failed takes
-- have no effect and are omitted. The history stores full flags since the
-- most recent restoration, newest first. A new grant can occur at any
-- occupancy, including between two refunds.
inductive History (cap : Nat) : Nat → Nat → List Bool → Prop where
  | idle : History cap (2 * cap) cap []
  | take {raw free seen n next} : History cap raw free seen → 0 < n →
      reserve raw n = some next → History cap next (free - n) seen
  | give {raw free seen n} (full : Bool) : History cap raw free seen → 0 < n →
      free + n ≤ cap → History cap (refund cap raw n full).1 (free + n)
        (if free + n = cap then [] else full :: seen)

theorem invariant {cap raw free seen} (h : History cap raw free seen) :
    raw = pack free (seen.any id) ∧ raw ≤ 2 * cap := by
  induction h with
  | idle => simp [pack]
  | take prior pos step ih =>
    obtain ⟨eq, bound⟩ := ih
    rw [eq, funded] at step
    split at step
    · rw [← Option.some.inj step]
      rw [eq] at bound
      unfold pack at *
      omega
    · contradiction
  | give full prior pos valid ih =>
    rw [ih.1, returned _ _ _ _ _ pos]
    split
    · simp [pack] <;> omega
    · have bound (free : Nat) (p : Bool) (lt : free < cap) : pack free p ≤ 2 * cap := by
        cases p <;> simp [pack] <;> omega
      simp only [List.any_cons, id_eq, Bool.or_comm, true_and]
      exact bound _ _ (by omega)

-- RequestBodyBudget::available observes exactly the free credit.
theorem available {cap raw free seen} (h : History cap raw free seen) :
    raw / 2 = free ∧ (marked raw = true ↔ true ∈ seen) := by
  rw [(invariant h).1, (decode _ _).1, (decode _ _).2]
  simp [List.any_eq_true]

-- Restoring credit clears the bit regardless of which body returns last.
-- Eligibility at the update cannot guarantee idleness at the later call,
-- eventual full credit, a bound on execution time or memory recovery.
theorem eligible {cap raw free seen} (h : History cap raw free seen)
    (n : Nat) (full : Bool) (positive : 0 < n) :
    (refund cap raw n full).2 = true ↔ free + n = cap ∧ true ∈ full :: seen := by
  rw [(invariant h).1, returned _ _ _ _ _ positive]
  split <;> simp [*, List.any_eq_true, or_comm]

end Carry

-- Native 64-bit diagnostic. Reject impossible states and unfunded steps.
def main (args : List String) : IO Unit := do
  for arg in args do
    let some [cap, raw, n, op] := (arg.splitOn ",").mapM String.toNat?
      | do
        IO.println "invalid"
        continue
    if cap > 9223372036854775807 || raw > 2 * cap then
      IO.println "invalid"
    else if op = 0 then
      match Carry.reserve raw n with
      | some next => IO.println s!"{next} 0"
      | none => IO.println "invalid"
    else if op ≤ 2 && raw / 2 + n ≤ cap then
      let (next, call) := Carry.refund cap raw n (op == 2)
      IO.println s!"{next} {call.toNat}"
    else
      IO.println "invalid"
