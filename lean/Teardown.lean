import Std

namespace Teardown
-- Successful receives after output shutdown. Times are monotonic offsets
-- at read admission. A zero count denotes EOF. Timeout or I/O failure
-- ends the trace. No assumption about when TCP delivers a FIN is made.
structure Read where
  startMs : Nat
  bytes : Nat

def eligible (r : Read) : Bool :=
  r.startMs < 100 && 0 < r.bytes && r.bytes ≤ 8192

def discard : Nat → List Read → List Read
  | 0, _ | _, [] => []
  | n+1, r::rs =>
    if eligible r then r :: discard n rs else []

-- The contract uses an absolute cutoff independent of prior progress.
theorem exactPrefix (n : Nat) (xs : List Read) :
    discard n xs = (xs.takeWhile eligible).take n := by
  induction n generalizing xs with
  | zero => simp [discard]
  | succ n ih =>
    cases xs with
    | nil => rfl
    | cons r rs =>
      cases h : eligible r <;> simp [discard, List.takeWhile, h, ih]

theorem bounded (n : Nat) (xs : List Read) :
    ((discard n xs).map Read.bytes).sum ≤ n * 8192 ∧
    ∀ r ∈ discard n xs, r.startMs < 100 := by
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

theorem limit (xs : List Read) :
    ((discard 8 xs).map Read.bytes).sum ≤ 65536 ∧
    ∀ r ∈ discard 8 xs, r.startMs < 100 := bounded 8 xs

-- A trace containing a single late byte distinguishes a fixed deadline
-- from an idle timeout renewed by the first read.
example : (discard 8 [⟨99,1⟩,⟨100,1⟩]).length = 1 := by rfl
#print axioms exactPrefix
#print axioms limit
end Teardown
