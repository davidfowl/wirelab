import Std

namespace Teardown
-- Successful receives after output shutdown. Times are monotonic offsets
-- at read admission. A zero count denotes EOF. Timeout or I/O failure
-- ends the trace. No assumption about when TCP delivers a FIN is made.
-- Start and cutoff use the same tick unit.
structure Read where
  start : Nat
  bytes : Nat

def eligible (cutoff : Nat) (r : Read) : Bool :=
  r.start < cutoff && 0 < r.bytes && r.bytes ≤ 8192

def discard (cutoff : Nat) : Nat → List Read → List Read
  | 0, _ | _, [] => []
  | n+1, r::rs =>
    if eligible cutoff r then r :: discard cutoff n rs else []

-- The contract uses an absolute cutoff independent of prior progress.
theorem exactPrefix (cutoff n : Nat) (xs : List Read) :
    discard cutoff n xs = (xs.takeWhile (eligible cutoff)).take n := by
  induction n generalizing xs with
  | zero => simp [discard]
  | succ n ih =>
    cases xs with
    | nil => rfl
    | cons r rs =>
      cases h : eligible cutoff r <;> simp [discard, List.takeWhile, h, ih]

theorem bounded (cutoff n : Nat) (xs : List Read) :
    ((discard cutoff n xs).map Read.bytes).sum ≤ n * 8192 ∧
    ∀ r ∈ discard cutoff n xs, r.start < cutoff := by
  induction n generalizing xs with
  | zero => simp [discard]
  | succ n ih =>
    cases xs with
    | nil => simp [discard]
    | cons r rs =>
      obtain ⟨size, time⟩ := ih rs
      simp only [discard]
      split
      next h =>
        simp [eligible] at h
        simp only [List.map_cons, List.sum_cons, List.mem_cons]
        constructor
        · omega
        · intro x hx
          rcases hx with rfl | hx
          · exact h.1.1
          · exact time x hx
      next => simp

-- C# and Blood stop only at EOF or the cutoff. A read count at least as
-- long as the trace leaves the time test as the only limit.
theorem timeOnly (cutoff : Nat) (xs : List Read) :
    discard cutoff xs.length xs = xs.takeWhile (eligible cutoff) := by
  rw [exactPrefix]
  exact List.take_of_length_le (List.takeWhile_sublist _).length_le

-- Rattle also stops after eight reads.
theorem limit (xs : List Read) :
    ((discard 100 8 xs).map Read.bytes).sum ≤ 65536 ∧
    ∀ r ∈ discard 100 8 xs, r.start < 100 := bounded 100 8 xs

-- A trace containing a single late byte distinguishes a fixed deadline
-- from an idle timeout renewed by the first read.
example : (discard 100 8 [⟨99,1⟩,⟨100,1⟩]).length = 1 := by rfl
#print axioms exactPrefix
#print axioms bounded
#print axioms timeOnly
#print axioms limit
end Teardown
