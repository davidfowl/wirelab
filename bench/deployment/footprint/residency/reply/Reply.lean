import Std

namespace Reply

-- One request. The client stamps write start w, complete status line r
-- and checked reply f on a clock whose origin is o. The server stamps
-- send call s and return e on the parent clock. Do not assume that a
-- client read waits for the thread recording e to run again.
inductive State where
  | checked | status | dispatch | waiting | sending | returned
  deriving DecidableEq

def label : State → String
  | .checked => "checked"
  | .status => "status"
  | .dispatch => "dispatch"
  | .waiting => "waiting"
  | .sending => "sending"
  | .returned => "returned"

theorem label_injective (x y : State) (h : label x = label y) : x = y := by
  cases x <;> cases y <;> simp [label] at *

def classify (o d w s e r f : Nat) : State :=
  if f ≤ d then .checked
  else if r ≤ d then .status
  else if w > d then .dispatch
  else if s > o + d then .waiting
  else if e > o + d then .sending
  else .returned

-- Facts at the deadline, independently of the classifier's branch order.
def holds (o d w s e r f : Nat) : State → Prop
  | .checked => f ≤ d
  | .status => r ≤ d ∧ d < f
  | .dispatch => w > d
  | .waiting => w ≤ d ∧ s > o + d
  | .sending => s ≤ o + d ∧ o + d < e ∧ r > d
  | .returned => e ≤ o + d ∧ r > d

abbrev valid (lo hi w s e r f : Nat) :=
  lo ≤ hi ∧ hi + w ≤ s ∧ s ≤ lo + r ∧ s ≤ e ∧ r ≤ f

-- At any admissible origin, a state holds exactly when it is selected.
theorem verdict (lo hi o d w s e r f : Nat) (ok : valid lo hi w s e r f)
    (low : lo ≤ o) (high : o ≤ hi) (q : State) :
    holds o d w s e r f q ↔ classify o d w s e r f = q := by
  unfold valid at ok
  unfold classify
  split
  · cases q <;> simp [holds] <;> omega
  split
  · cases q <;> simp [holds] <;> omega
  split
  · cases q <;> simp [holds] <;> omega
  split
  · cases q <;> simp [holds] <;> omega
  split <;> cases q <;> simp [holds] <;> omega

theorem partition (lo hi o d w s e r f : Nat) (ok : valid lo hi w s e r f)
    (low : lo ≤ o) (high : o ≤ hi) :
    ∃ q, holds o d w s e r f q ∧ ∀ q', holds o d w s e r f q' → q = q' := by
  simp only [verdict lo hi o d w s e r f ok low high]
  exact ⟨_, rfl, fun _ h => h⟩

-- Each class is an interval of possible origins. If endpoints differ,
-- an intermediate state can be different from both of them.
theorem agreement (lo hi o d w s e r f : Nat) (ok : valid lo hi w s e r f)
    (low : lo ≤ o) (high : o ≤ hi)
    (same : classify lo d w s e r f = classify hi d w s e r f) :
    classify o d w s e r f = classify lo d w s e r f := by
  let q := classify lo d w s e r f
  have left : holds lo d w s e r f q :=
    (verdict lo hi lo d w s e r f ok (Nat.le_refl _) ok.1 q).mpr rfl
  have right : holds hi d w s e r f q :=
    (verdict lo hi hi d w s e r f ok ok.1 (Nat.le_refl _) q).mpr same.symm
  apply (verdict lo hi o d w s e r f ok low high q).mp
  generalize q = v at left right ⊢
  cases v <;> simp only [holds] at * <;> omega

-- A checked response can precede send return, even on an aligned clock.
#guard classify 0 10 5 7 16 9 10 == .checked
#guard classify 0 10 5 7 16 10 11 == .status
#guard classify 0 10 11 11 12 13 14 == .dispatch
#guard classify 0 10 10 11 12 13 14 == .waiting
#guard classify 0 10 10 10 12 13 14 == .sending
#guard classify 0 10 10 10 10 13 14 == .returned

end Reply

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [lo, hi, d, w, s, e, r, f] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected lo hi deadline write send return status checked")
    if ¬ Reply.valid lo hi w s e r f then
      throw (IO.userError "invalid origin or reply clocks")
    let atOrigin := fun o => Reply.label (Reply.classify o d w s e r f)
    IO.println s!"{atOrigin lo} {atOrigin hi}"
