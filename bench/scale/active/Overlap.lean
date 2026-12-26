import Std

namespace Overlap

-- An explicit family of counterexamples for any positive number of
-- clients. Tick 0 is the wave release. Every local write returns at 1
-- and every client checks its reply at n + 3. Handlers take one tick.
structure Service where
  start : Nat
  finish : Nat

def active (s : Service) (t : Nat) : Prop :=
  s.start ≤ t ∧ t < s.finish

def fits (n : Nat) (s : Service) : Prop :=
  1 ≤ s.start ∧ s.start < s.finish ∧ s.finish ≤ n + 3

def serial (i : Nat) : Service := ⟨i + 2, i + 3⟩

def parallel (_ : Nat) : Service := ⟨2, 3⟩

-- Both schedules even satisfy the extra assumption that the handler
-- starts after the client write returns. The benchmark cannot assume it.
theorem sameObservations (n : Nat) :
    (∀ i, i < n → fits n (serial i) ∧ fits n (parallel i)) ∧
    (∀ i j t, active (serial i) t → active (serial j) t → i = j) ∧
    (∀ i, i < n → active (parallel i) 2) := by
  simp only [fits, serial, parallel, active]
  constructor
  · intro i hi
    omega
  constructor
  · intro i j t hi hj
    omega
  · intro i hi
    omega

-- For nonempty half-open wait intervals, a common tick exists exactly
-- when the last write returns strictly before the first checked reply.
theorem twoWaiters (a b c d : Nat) :
    (∃ t, (a ≤ t ∧ t < b) ∧ (c ≤ t ∧ t < d)) ↔ max a c < min b d := by
  constructor
  · rintro ⟨t, ha, hc⟩
    omega
  · intro h
    exact ⟨max a c, by omega⟩

end Overlap
