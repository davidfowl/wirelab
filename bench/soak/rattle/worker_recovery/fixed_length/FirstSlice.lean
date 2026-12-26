import bench.soak.rattle.worker_recovery.burst.Capacity

namespace FirstSlice

-- Model the fresh buffered request vector in first.patch. RequestBody.step
-- invokes its callback only for a positive decoded slice. A zero here means
-- no payload callback. The first callback consumes the optional length,
-- then all appends use the ordinary growth rule from Burst.
def capacity (declared : Option Nat) : List Nat → Nat
  | [] => 0
  | 0 :: rest => capacity declared rest
  | (n + 1) :: rest => Burst.finish 0 (declared.getD 0) ((n + 1) :: rest)

theorem noPayload (declared : Option Nat) (parts : List Nat) (empty : parts.sum = 0) :
    capacity declared parts = 0 := by
  induction parts with
  | nil => rfl
  | cons n rest ih =>
    cases n with
    | zero => exact ih (by simpa using empty)
    | succ n => simp only [List.sum_cons] at empty; omega

-- The list may stop at any prefix, including a partial upload. Assume
-- each append fits the admitted length, allocation succeeds, and arithmetic
-- does not overflow. Capacity is in byte slots, independent of RSS.
theorem fixed (length : Nat) (parts : List Nat) (fits : parts.sum ≤ length) :
    capacity (some length) parts = if parts.sum = 0 then 0 else length := by
  induction parts with
  | nil => rfl
  | cons n rest ih =>
    cases n with
    | zero => simpa [capacity] using ih (by simpa using fits)
    | succ n =>
      have pos : ((n + 1) :: rest).sum ≠ 0 := by rw [List.sum_cons]; omega
      rw [if_neg pos, capacity]
      exact Burst.granted length _ fits

theorem chunked (parts : List Nat) :
    capacity none parts = Burst.finish 0 0 parts := by
  induction parts with
  | nil => rfl
  | cons n rest ih =>
    cases n with
    | zero => simpa [capacity, Burst.finish, Burst.reserve] using ih
    | succ n => rfl

-- An eager allocator agrees on every complete fixed-length upload.
-- An end-only check therefore misses the no-payload distinction.
theorem complete (length : Nat) (parts : List Nat) (done : parts.sum = length) :
    capacity (some length) parts = Burst.finish 0 length parts := by
  have fits : parts.sum ≤ length := by omega
  rw [fixed length parts fits, Burst.granted length parts fits, done]
  split <;> omega

example : capacity (some 4194304) [0, 0] ≠ Burst.finish 0 4194304 [0, 0] := by decide

-- Treating a chunked admission limit as a length fails the last check.
example : capacity (some 4194304) [0, 0] = 0 := by decide
example : capacity (some 4194304) [0, 1] = 4194304 := by decide
example : capacity none [0, 1] = 8 := by decide

#print axioms noPayload
#print axioms fixed
#print axioms chunked
#print axioms complete
end FirstSlice
