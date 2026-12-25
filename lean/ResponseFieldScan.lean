import Std

namespace ResponseFieldScan

-- RFC 9110 §5.5. This is the narrower application writer profile. Received
-- field values can contain obs-text, so their alphabet differs.
abbrev Bytes := List UInt8

def allowed (b : UInt8) : Bool :=
  b == 9 || decide (32 ≤ b ∧ b ≤ 126)

-- Model the unsigned comparisons in Response::field_value. A block
-- succeeds only when all 16 lanes satisfy this mask.
def lane (b : UInt8) : Bool :=
  (decide (32 ≤ b) && decide (b ≤ 126)) || b == 9

theorem byte (b : UInt8) : lane b = allowed b := by
  simp [lane, allowed, Bool.or_comm]

def blocks (xs : Bytes) : Bool :=
  if xs.length < 16 then xs.all allowed
  else (xs.take 16).all lane && blocks (xs.drop 16)
termination_by xs.length
decreasing_by simp; omega

-- Each step accounts for the entire prefix, including interior blocks.
-- The last scalar suffix may be empty.
theorem partition (xs : Bytes) : blocks xs = xs.all allowed := by
  rw [blocks]
  split
  · rfl
  · rw [partition (xs.drop 16), funext byte, ← List.all_append, List.take_append_drop]
termination_by xs.length
decreasing_by simp; omega

def scan (cutoff : Nat) (xs : Bytes) : Bool :=
  if xs.length ≥ cutoff then blocks xs else xs.all allowed

-- Tuning the crossover or disabling SIMD cannot affect acceptance.
theorem exact (cutoff : Nat) (xs : Bytes) :
    scan cutoff xs = true ↔ ∀ b ∈ xs, b = 9 ∨ (32 ≤ b ∧ b ≤ 126) := by
  simp [scan, partition, List.all_eq_true, allowed]

-- A skipped block would pass this control if the only invalid byte were
-- in that block. The prefix and suffix lengths need not be aligned.
theorem interior (pre post : Bytes) : scan 4096 (pre ++ 127 :: post) = false := by
  simp [scan, partition, List.all_append, allowed]
  <;> decide

-- A scanner that advances by two blocks after testing just one would
-- accept this value. Its only invalid byte begins the second block.
theorem skippedBlock :
    let xs : Bytes := List.replicate 16 65 ++ 127 :: List.replicate 31 65
    ((xs.take 16).all lane && blocks (xs.drop 32)) = true ∧ blocks xs = false := by
  simp only [partition]
  decide

#print axioms partition
#print axioms exact
#print axioms interior
#print axioms skippedBlock
end ResponseFieldScan
