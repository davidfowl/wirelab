import Std

namespace MixedStop

-- Elapsed time is always relative to the original stop, in 100 ns ticks.
-- None means cancel. Some n requests another one-shot wake in n ms.
def wake (grace elapsed : Nat) : Option Nat :=
  if elapsed < grace then some ((grace - elapsed + 9999) / 10000) else none

theorem cancel_iff (grace elapsed : Nat) :
    wake grace elapsed = none ↔ grace ≤ elapsed := by
  unfold wake
  split <;> simp_all <;> omega

-- A positive delay, never a fresh grace. Requested time may round up by
-- less than one millisecond. This makes no assumption about delivery lag.
theorem rearm (grace elapsed ms : Nat) (h : wake grace elapsed = some ms) :
    0 < ms ∧ grace ≤ elapsed + ms * 10000 ∧ elapsed + ms * 10000 < grace + 10000 := by
  unfold wake at h
  split at h <;> simp_all <;> omega

-- Repeated early notifications cannot cancel the handler.
theorem early (grace : Nat) (callbacks : List Nat)
    (before : ∀ t ∈ callbacks, t < grace) :
    none ∉ callbacks.map (wake grace) := by
  simp only [List.mem_map, cancel_iff]
  rintro ⟨t, ht, due⟩
  exact (Nat.not_le.mpr (before t ht)) due

example : [7500000, 9995000, 10000000].map (wake 10000000) =
    [some 250, some 1, none] := by decide

#print axioms cancel_iff
#print axioms rearm
#print axioms early
end MixedStop
