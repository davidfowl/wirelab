import Std

namespace Order

-- #173. All samples must refer to the same exchange on one clock.
-- The observer must bound packet receipt p and the successful retirement
-- compare-exchange c. Neither timestamp is assumed equal to a log entry.
def Sound (lo hi verified follow candidate decision : Nat) : Prop :=
  ∀ p c : Nat, lo ≤ p → p ≤ hi → candidate ≤ c → c ≤ decision →
    (decision < lo → c < p) ∧
    (hi < candidate ∧ decision < verified → p < c ∧ c < verified) ∧
    (verified < candidate ∧ decision < follow → verified < c ∧ c < follow) ∧
    (follow < candidate → follow < c)

theorem checked (lo hi verified follow candidate decision : Nat)
    (_bounds : lo ≤ hi) (_receipt : hi ≤ verified) (_client : verified ≤ follow)
    (_worker : candidate ≤ decision) :
    Sound lo hi verified follow candidate decision := by
  intro p c hp hq hc hd
  omega

-- Necessity for the packet boundary. Choosing opposite endpoints gives
-- witnesses against either strict order whenever the intervals touch or
-- overlap. Replacing a strict comparison by ≤ would admit a tie.
theorem boundary (lo hi candidate decision : Nat)
    (bounds : lo ≤ hi) (worker : candidate ≤ decision) :
    ((∀ p c : Nat, lo ≤ p → p ≤ hi → candidate ≤ c → c ≤ decision → c < p)
      ↔ decision < lo) ∧
    ((∀ p c : Nat, lo ≤ p → p ≤ hi → candidate ≤ c → c ≤ decision → p < c)
      ↔ hi < candidate) := by
  constructor
  · exact ⟨fun h => h lo decision (Nat.le_refl _) bounds worker (Nat.le_refl _),
           fun _ _ _ _ _ _ _ => by omega⟩
  · exact ⟨fun h => h hi candidate bounds (Nat.le_refl _) (Nat.le_refl _) worker,
           fun _ _ _ _ _ _ _ => by omega⟩

-- On strict overlap the same observations even admit opposite orders.
theorem ambiguous (lo hi candidate decision : Nat)
    (bounds : lo ≤ hi) (worker : candidate ≤ decision)
    (left : candidate < hi) (right : lo < decision) :
    (∃ p c : Nat, lo ≤ p ∧ p ≤ hi ∧ candidate ≤ c ∧ c ≤ decision ∧ c < p) ∧
    (∃ p c : Nat, lo ≤ p ∧ p ≤ hi ∧ candidate ≤ c ∧ c ≤ decision ∧ p < c) :=
  ⟨⟨hi, candidate, bounds, (Nat.le_refl _), (Nat.le_refl _), worker, left⟩,
   ⟨lo, decision, (Nat.le_refl _), bounds, worker, (Nat.le_refl _), right⟩⟩

#print axioms checked
#print axioms boundary
#print axioms ambiguous
end Order
