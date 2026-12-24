import Std

namespace PoolView
-- At a complete final, a proxy sees its own counts and the origin close flag.
-- This abstraction has no acknowledgement of consumption or future draining.
structure Seen where
  size : Nat
  received : Nat
  forwarded : Nat
  close : Bool
  deriving DecidableEq

def possible (v : Seen) (taken : Nat) : Prop :=
  taken ≤ v.forwarded ∧ v.forwarded ≤ v.received ∧ v.received ≤ v.size

def eligible (v : Seen) (taken : Nat) : Prop :=
  taken = v.size ∧ v.close = false

def sound (policy : Seen → Bool) : Prop :=
  ∀ v n, possible v n → policy v = true → eligible v n

-- Even forwarding the whole request leaves two possible histories.
theorem hidden (k : Nat) (positive : 0 < k) :
    let v : Seen := ⟨k,k,k,false⟩
    possible v k ∧ possible v 0 ∧ eligible v k ∧ ¬ eligible v 0 := by
  simp [possible,eligible,Nat.ne_of_lt positive]

-- Most permissive safe policy given exactly these observations.
def conservative (v : Seen) : Bool := v.size == 0 && !v.close

theorem strongest (p : Seen → Bool) :
    sound p ↔ ∀ v n, possible v n → p v = true → conservative v = true := by
  constructor
  · intro h v n bounds granted
    have hz := h v 0 ⟨Nat.zero_le _,bounds.2⟩ granted
    simp [conservative,hz.1.symm,hz.2]
  · intro h v n bounds granted
    have hc := h v n bounds granted
    simp [conservative] at hc
    unfold possible at bounds
    exact ⟨by omega,hc.2⟩

theorem safe : sound conservative := (strongest _).mpr (fun _ _ _ h => h)

theorem noExact (p : Seen → Bool) (k : Nat) (positive : 0 < k) :
    ¬ (∀ n, possible ⟨k,k,k,false⟩ n →
      (p ⟨k,k,k,false⟩ = true ↔ eligible ⟨k,k,k,false⟩ n)) := by
  intro h
  obtain ⟨full,empty,yes,no⟩ := hidden k positive
  exact no ((h 0 empty).mp ((h k full).mpr yes))

-- Separate checks on TLC's terminal output, including reuse when justified.
def check (size received forwarded consumed : Nat)
    (closeFront closeBack reuseFront reuseBack : Bool) : Bool :=
  decide (consumed ≤ forwarded ∧ forwarded ≤ received ∧ received ≤ size) &&
  (reuseFront == (received == size && !closeFront)) &&
  (reuseBack == (consumed == size && !closeBack))

theorem meaning (s r f c : Nat) (x y a b : Bool) :
    check s r f c x y a b = true ↔
      possible ⟨s,r,f,y⟩ c ∧
      (a = true ↔ eligible ⟨s,r,f,x⟩ r) ∧ (b = true ↔ eligible ⟨s,r,f,y⟩ c) := by
  cases a <;> cases b <;> by_cases u : r = s <;> by_cases v : c = s <;> simp [check,possible,eligible,and_assoc,u,v]

#print axioms meaning
#print axioms hidden
#print axioms strongest
#print axioms safe
#print axioms noExact
end PoolView
