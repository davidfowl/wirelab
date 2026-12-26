import Std

namespace Queue

-- Split the wall bracket at the diagnostic threshold. All units are ns.
-- Assume an exact total of runnable wait contained in this bracket, with
-- no restrictions on its placement. This does not verify Linux accounting
-- or identify what the thread was doing at the threshold itself.
def feasible (pre post wait : Nat) : Bool := decide (wait ≤ pre + post)

def bounds (pre post wait : Nat) : Nat × Nat :=
  (wait - post, min wait pre)

def splitWait (pre post wait left right : Nat) : Prop :=
  left ≤ pre ∧ right ≤ post ∧ left + right = wait

theorem crossing (start lo hi : Nat)
    (early : lo < start + 100000000) (late : start + 100000000 ≤ hi) :
    let target := start + 100000000
    0 < target - lo ∧ (target - lo) + (hi - target) = hi - lo := by
  omega

theorem possible (pre post wait : Nat) :
    feasible pre post wait = true ↔ ∃ left right, splitWait pre post wait left right := by
  simp only [feasible, decide_eq_true_eq, splitWait]
  constructor
  · intro fits
    exact ⟨wait - post, min wait post, by omega⟩
  · rintro ⟨left, right, h⟩
    omega

-- Necessity and sufficiency for every integer in the inclusive range.
theorem sharp (pre post wait left : Nat) :
    (∃ right, splitWait pre post wait left right) ↔
      (bounds pre post wait).1 ≤ left ∧ left ≤ (bounds pre post wait).2 := by
  simp only [bounds, splitWait]
  constructor
  · rintro ⟨right, h⟩
    omega
  · intro h
    exact ⟨wait - left, by omega⟩

theorem endpoints (pre post wait : Nat) (fits : feasible pre post wait = true) :
    let range := bounds pre post wait
    splitWait pre post wait range.1 (wait - range.1) ∧
    splitWait pre post wait range.2 (wait - range.2) := by
  simp only [feasible, decide_eq_true_eq, splitWait, bounds] at *
  omega

-- The worker can select anywhere between two clock reads, including
-- outside the measured bracket. A cut before lo has zero observed wait
-- on its left. A cut after hi puts the entire observed wait there.
def window (lo hi first last wait : Nat) : Option (Nat × Nat) :=
  if lo ≤ hi ∧ first ≤ last ∧ wait ≤ hi - lo then
    some (wait - (hi - first), min wait (last - lo))
  else none

theorem windowSharp (lo hi first last wait left : Nat)
    (bracket : lo ≤ hi) (ordered : first ≤ last) :
    (∃ t right, first ≤ t ∧ t ≤ last ∧
      splitWait (min (hi - lo) (t - lo)) (min (hi - lo) (hi - t)) wait left right) ↔
    ∃ low high, window lo hi first last wait = some (low, high) ∧ low ≤ left ∧ left ≤ high := by
  unfold window splitWait
  split
  · simp only [Option.some.injEq, Prod.mk.injEq]
    constructor
    · rintro ⟨t, right, h⟩
      exact ⟨_, _, ⟨rfl, rfl⟩, by omega⟩
    · rintro ⟨low, high, ⟨rfl, rfl⟩, h⟩
      by_cases zero : left = 0
      · exact ⟨first, wait, by omega⟩
      · exact ⟨max first (lo + left), wait - left, by omega⟩
  · simp only [reduceCtorEq, false_and, exists_false, iff_false]
    rintro ⟨t, right, h⟩
    omega

#print axioms windowSharp

-- With a 50 ms bracket on either side, the whole 50 ms can fall on
-- either side. A wait exceeding the post interval by one ns forces at
-- least one ns before the threshold. A crossing at hi leaves no post time.
theorem equality :
    let n := 50000000
    splitWait n n n 0 n ∧ splitWait n n n n 0 ∧
    bounds n n (n + 1) = (1, n) ∧ bounds n 0 n = (n, n) ∧
    feasible n n (2 * n + 1) = false := by
  unfold splitWait
  decide

#print axioms crossing
#print axioms possible
#print axioms sharp
#print axioms endpoints
#print axioms equality
end Queue
