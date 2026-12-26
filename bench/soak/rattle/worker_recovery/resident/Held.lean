import Std

namespace Held

-- #257. One entry per simultaneously held buffered callback, each with
-- a distinct live reservation. The complete decoded body fits the limit.
-- Only the payload length is counted here. Vector capacity, allocator
-- retention, resident pages and the timing of refunds are outside the model.
structure Body (limit : Nat) where
  size : Nat
  fits : size ≤ limit
  chunked : Bool

variable {limit : Nat}

def charge (b : Body limit) := if b.chunked then limit else b.size
def live (held : List (Body limit)) := (held.map Body.size).sum
def charged (held : List (Body limit)) := (held.map charge).sum

-- Mixed rosters are allowed. A known length adds exactly its live bytes.
theorem bounds (held : List (Body limit)) :
    live held ≤ charged held ∧ charged held ≤ held.length * limit := by
  induction held with
  | nil => simp [live, charged]
  | cons b rest ih =>
    have fits := b.fits
    simp only [live, charged, List.map_cons, List.sum_cons, List.length_cons, Nat.succ_mul] at ih ⊢
    unfold charge at ih ⊢
    split <;> omega

-- A uniform chunked roster always costs n full grants. A fixed-length
-- roster of the same size with the same payloads pays only for those bytes.
theorem uniform (n : Nat) (b : Body limit) :
    live (List.replicate n b) = n * b.size ∧
    charged (List.replicate n b) = n * charge b := by
  induction n with
  | zero => simp [live, charged]
  | succ n ih =>
    simp only [live, charged, List.replicate_succ, List.map_cons, List.sum_cons, Nat.succ_mul] at ih ⊢
    omega

-- Eight 4 MiB grants fill 32 MiB, even with only eight live bytes.
def tiny : Body 4194304 := ⟨1, by decide, true⟩
def full : Body 4194304 := ⟨4194304, by decide, false⟩

theorem creditCannotIdentifyPayload :
    charged (List.replicate 8 full) = 33554432 ∧
    charged (List.replicate 8 tiny) = charged (List.replicate 8 full) ∧
    live (List.replicate 8 tiny) = 8 ∧
    live (List.replicate 8 full) = 33554432 := by decide

#print axioms bounds
#print axioms uniform
#print axioms creditCannotIdentifyPayload
end Held
