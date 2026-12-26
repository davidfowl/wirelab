import Std

namespace BloodTx

-- One socket and follow-up, in monotonic ns. Assume the final empty
-- receive is in [selected, retired] and the matching software transmit
-- timestamp is in [lo, hi]. TX does not establish arrival at the server.
inductive Label where
  | before_attempt | between | after_tx | unresolved
  deriving DecidableEq

def classify (attempt lo hi selected retired : Nat) : Label :=
  if retired < attempt then .before_attempt
  else if attempt < selected ∧ retired < lo then .between
  else if hi < selected then .after_tx
  else .unresolved

def Valid (attempt lo hi selected retired : Nat) (label : Label) : Prop :=
  let possible := fun r tx => selected ≤ r ∧ r ≤ retired ∧ lo ≤ tx ∧ tx ≤ hi
  match label with
  | .before_attempt => ∀ r tx, possible r tx → r < attempt ∧ r < tx
  | .between => ∀ r tx, possible r tx → attempt < r ∧ r < tx
  | .after_tx => ∀ r tx, possible r tx → attempt < r ∧ tx < r
  | .unresolved => ∃ r tx, possible r tx ∧ (r = attempt ∨ r = tx)

-- An unresolved row admits at least one tie. Consequently none of the
-- three strict orderings holds for all choices of the two hidden instants.
theorem checked (attempt lo hi selected retired : Nat) (label : Label)
    (client : attempt ≤ lo) (txBounds : lo ≤ hi) (worker : selected ≤ retired)
    (recorded : classify attempt lo hi selected retired = label) :
    Valid attempt lo hi selected retired label := by
  subst label
  unfold classify
  split
  · simp only [Valid]
    intros
    omega
  split
  · simp only [Valid]
    intros
    omega
  split
  · simp only [Valid]
    intros
    omega
  simp only [Valid]
  by_cases h : selected ≤ attempt
  · exact ⟨attempt, lo, by omega⟩
  · exact ⟨max selected lo, max selected lo, by omega⟩

-- Even knowing that every possible receive preceded TX does not put it
-- on a particular side of the send attempt.
theorem spanning (attempt lo hi selected retired : Nat)
    (left : selected < attempt) (right : attempt < retired)
    (early : retired < lo) (bounds : lo ≤ hi) :
    classify attempt lo hi selected retired = .unresolved ∧
    ∀ tx, lo ≤ tx → tx ≤ hi → selected < attempt ∧ attempt < retired ∧ retired < tx := by
  unfold classify
  split
  · omega
  split
  · omega
  split
  · omega
  exact ⟨rfl, fun _ _ _ => by omega⟩

example : classify 10 20 30 5 10 = .unresolved := by decide
example : classify 10 20 30 11 20 = .unresolved := by decide
example : classify 10 20 30 30 31 = .unresolved := by decide

#print axioms checked
#print axioms spanning
end BloodTx

namespace BloodTx

-- Relative to the prior GET attempt, assume the idle mark is nonnegative.
-- Repeat launch 12 has no worker log. A 100 ms minimum rules out selection
-- before the attempt, but allows one before even the earliest possible TX.
theorem ordinary :
    (∀ mark selected : Nat, mark + 100000000 ≤ selected → 68078382 < selected) ∧
    (∃ mark selected retired : Nat, mark + 100000000 ≤ selected ∧
      68078382 < selected ∧ selected ≤ retired ∧ retired < 128967444) := by
  constructor
  · intros
    omega
  · exact ⟨1000000, 102000000, 103000000, by decide⟩

#print axioms ordinary
end BloodTx
