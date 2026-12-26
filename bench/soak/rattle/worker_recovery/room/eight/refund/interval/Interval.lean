import Std

namespace Interval

-- One successful update of the shared diagnostic credit word. The low
-- three bits count qualifying returns since the last cleanup selection.
def pack (free count : Nat) := 8 * free + count

def reserve (raw n : Nat) : Option Nat :=
  if 8 * n ≤ raw then some (raw - 8 * n) else none

-- In the enabled diagnostic, full means a successful 4194304-byte
-- collection. A one-byte chunked body has the same charge but adds zero.
-- Use the old value from the successful update. Retrying is effect free.
def refund (cap raw n : Nat) (full : Bool) : Nat × Bool :=
  if n = 0 then (raw, false) else
    let free := raw / 8 + n
    let count := raw % 8 + full.toNat
    if count = 8 ∨ (free = cap ∧ 0 < count) then (pack free 0, true)
    else (pack free count, false)

-- interval.patch clears the counter unconditionally at capacity, even
-- when a tiny-only interval ends with count zero and makes no call.
theorem update (cap raw n : Nat) (large : Bool) (positive : 0 < n) :
    refund cap raw n large =
      let free := raw / 8 + n
      let count := raw % 8 + large.toNat
      let pending := if free = cap ∨ count = 8 then 0 else count
      let call := decide (count = 8 ∨ (free = cap ∧ count ≠ 0))
      (pack free pending, call) := by
  simp only [refund, Nat.ne_of_gt positive, if_false]
  generalize raw % 8 + large.toNat = count
  by_cases last : raw / 8 + n = cap
  · cases count <;> simp [last]
  · by_cases eighth : count = 8 <;> simp [last, eighth]

theorem decode (free count : Nat) (bounded : count < 8) :
    pack free count / 8 = free ∧ pack free count % 8 = count := by
  unfold pack
  omega

-- Even a count of seven cannot pay for an extra byte.
theorem funded (free count n : Nat) (bounded : count < 8) :
    reserve (pack free count) n =
      if n ≤ free then some (pack (free - n) count) else none := by
  have enough : 8 * n ≤ pack free count ↔ n ≤ free := by
    unfold pack
    omega
  simp only [reserve, enough]
  split
  · congr 1
    unfold pack
    omega
  · rfl

theorem zero (cap raw : Nat) (full : Bool) :
    reserve raw 0 = some raw ∧ refund cap raw 0 full = (raw, false) := by
  simp [reserve, refund]

-- Capacity at most usize::MAX / 8 leaves room for every retained count.
-- The count of eight triggers a reset before the word is packed.
theorem fits (cap free n count wordMax : Nat) (room : 8 * cap + 7 ≤ wordMax)
    (valid : free + n ≤ cap) (bounded : count < 8) :
    8 * n ≤ wordMax ∧ pack (free + n) count ≤ wordMax := by
  unfold pack
  omega

theorem oversized (cap raw n wordMax : Nat) (room : 8 * cap + 7 ≤ wordMax)
    (valid : raw ≤ 8 * cap) (large : wordMax / 8 < n) :
    reserve raw n = none := by
  unfold reserve
  rw [if_neg (by omega)]

theorem returned (cap free count n : Nat) (full : Bool)
    (bounded : count < 8) (positive : 0 < n) :
    refund cap (pack free count) n full =
      if count + full.toNat = 8 ∨ (free + n = cap ∧ 0 < count + full.toNat)
      then (pack (free + n) 0, true)
      else (pack (free + n) (count + full.toNat), false) := by
  simp only [refund, Nat.ne_of_gt positive, if_false, (decode free count bounded).1,
             (decode free count bounded).2]

-- History cap raw free seen. The last index counts qualifying returns
-- since the last true flag, independently of the packed representation.
-- Assume each return matches a live grant. Positive grants may interleave
-- at any occupancy. Omit failed takes and zero charges, which do nothing.
inductive History (cap : Nat) : Nat → Nat → Nat → Prop where
  | idle : History cap (8 * cap) cap 0
  | take {raw free seen n next} : History cap raw free seen → 0 < n →
      reserve raw n = some next → History cap next (free - n) seen
  | give {raw free seen n} (full : Bool) : History cap raw free seen → 0 < n →
      free + n ≤ cap → History cap (refund cap raw n full).1 (free + n)
        (if (refund cap raw n full).2 then 0 else seen + full.toNat)

theorem invariant {cap raw free seen} (h : History cap raw free seen) :
    raw = pack free seen ∧ seen < 8 ∧ raw ≤ 8 * cap := by
  induction h with
  | idle => simp [pack]
  | take prior pos step ih =>
    obtain ⟨eq, bounded, valid⟩ := ih
    rw [eq, funded _ _ _ bounded] at step
    split at step
    · rw [← Option.some.inj step]
      rw [eq] at valid
      unfold pack at *
      omega
    · contradiction
  | give full prior pos valid ih =>
    obtain ⟨eq, bounded, _⟩ := ih
    have bit : full.toNat ≤ 1 := by cases full <;> decide
    rw [eq, returned _ _ _ _ _ bounded pos]
    split <;> simp [pack] <;> omega

theorem available {cap raw free seen} (h : History cap raw free seen) :
    raw / 8 = free ∧ raw % 8 = seen := by
  obtain ⟨eq, bounded, _⟩ := invariant h
  rw [eq]
  exact decode _ _ bounded

theorem eligible {cap raw free seen} (h : History cap raw free seen)
    (n : Nat) (full : Bool) (positive : 0 < n) :
    (refund cap raw n full).2 = true ↔
      seen + full.toNat = 8 ∨ (free + n = cap ∧ 0 < seen + full.toNat) := by
  obtain ⟨eq, bounded, _⟩ := invariant h
  rw [eq, returned _ _ _ _ _ bounded positive]
  split <;> simp [*]

-- At most seven full returns remain unselected, even if credit never
-- reaches capacity. This bounds the number of qualifying returns only.
-- It gives no wall-clock bound on selection, actual calls or reclamation.
theorem eighth {cap raw free} (h : History cap raw free 7)
    (n : Nat) (positive : 0 < n) :
    refund cap raw n true = (pack (free + n) 0, true) := by
  rw [(invariant h).1, returned _ _ _ _ _ (by decide) positive]
  simp

end Interval

-- The native diagnostic uses 64-bit words. Invalid input includes a
-- nonzero retained count with full credit, overdraw and excess refunds.
def main (args : List String) : IO Unit := do
  for arg in args do
    let some [cap, raw, n, op] := (arg.splitOn ",").mapM String.toNat?
      | do
        IO.println "invalid"
        continue
    if cap > 2305843009213693951 || raw > 8 * cap then
      IO.println "invalid"
    else if op = 0 then
      match Interval.reserve raw n with
      | some next => IO.println s!"{next} 0"
      | none => IO.println "invalid"
    else if op ≤ 2 && raw / 8 + n ≤ cap then
      let (next, call) := Interval.refund cap raw n (op == 2)
      IO.println s!"{next} {call.toNat}"
    else
      IO.println "invalid"
