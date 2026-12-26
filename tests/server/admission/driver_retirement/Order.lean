import Std

namespace Retirement

-- The worker and client must refer to the same exchange on one clock.
-- The successful retirement CAS lies in [lo, hi]. Verification is a
-- client marker, and the attempt need not be a completed send.
inductive Label where
  | before_verify | between | after_attempt | unresolved
  deriving DecidableEq

def classify (verified attempt lo hi : Nat) : Label :=
  if hi < verified then .before_verify
  else if verified < lo ∧ hi < attempt then .between
  else if attempt < lo then .after_attempt
  else .unresolved

def Justified (verified attempt lo hi : Nat) : Label → Prop
  | .before_verify => ∀ r, lo ≤ r → r ≤ hi → r < verified
  | .between => ∀ r, lo ≤ r → r ≤ hi → verified < r ∧ r < attempt
  | .after_attempt => ∀ r, lo ≤ r → r ≤ hi → attempt < r
  | .unresolved => ∃ r, lo ≤ r ∧ r ≤ hi ∧ (r = verified ∨ r = attempt)

-- In the unresolved case a retirement tied with a client marker is
-- consistent with the observations, defeating all three strict claims.
theorem checked (verified attempt lo hi : Nat) (label : Label)
    (_client : verified ≤ attempt) (_worker : lo ≤ hi)
    (result : classify verified attempt lo hi = label) :
    Justified verified attempt lo hi label := by
  subst label
  unfold classify
  split
  · intro r _ _
    omega
  split
  · intro r _ _
    omega
  split
  · intro r _ _
    omega
  by_cases h : lo ≤ verified
  · exact ⟨verified, h, by omega, Or.inl rfl⟩
  · exact ⟨attempt, by omega, by omega, Or.inr rfl⟩

-- A threshold on the client pause has at most one change of outcome.
-- Allow either direction and either convention for a tie at the cutoff.
def SingleCut (reply : Nat → Bool) : Prop :=
  (∀ a b, a ≤ b → reply a = true → reply b = true) ∨
  (∀ a b, a ≤ b → reply b = true → reply a = true)

def NoCut (short lost long : Nat) : Prop :=
  ¬ ∃ reply : Nat → Bool, SingleCut reply ∧
    reply short = true ∧ reply lost = false ∧ reply long = true

-- Replay supplies two verified replies and an EOF from the same scan.
theorem noCut (short lost long : Nat) (left : short < lost) (right : lost < long) :
    NoCut short lost long := by
  rintro ⟨reply, inc | dec, a, b, c⟩
  · exact Bool.noConfusion (b.symm.trans (inc short lost (Nat.le_of_lt left) a))
  · exact Bool.noConfusion (b.symm.trans (dec lost long (Nat.le_of_lt right) c))

#print axioms noCut
#print axioms checked
end Retirement
