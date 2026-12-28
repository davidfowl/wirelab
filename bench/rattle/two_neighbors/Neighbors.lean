import Std

namespace TwoNeighbors

-- Labels follow immutable registration order. 0 and 1 are the
-- owner's own workers. 2 arrives clockwise and 3 counterclockwise.
def eligible (owner home w : Nat) : Prop :=
  owner < 4 ∧ home < 4 ∧ w < 2 ∧
    (owner = home ∨ (w = 1 ∧ (owner = (home+1)%4 ∨ owner = (home+3)%4)))

def tag (owner home w : Nat) :=
  if owner = home then w else if owner = (home+1)%4 then 2 else 3

theorem cases_for (owner home w : Nat) (x : eligible owner home w) :
    (owner = home ∧ w < 2 ∧ tag owner home w = w) ∨
    (owner = (home+1)%4 ∧ w = 1 ∧ tag owner home w = 2) ∨
    (owner = (home+3)%4 ∧ w = 1 ∧ tag owner home w = 3) := by
  unfold eligible at x
  unfold tag
  split
  · omega
  · split <;> omega

theorem unique (owner a i b j : Nat)
    (x : eligible owner a i) (y : eligible owner b j)
    (same : tag owner a i = tag owner b j) : a = b ∧ i = j := by
  have left := cases_for owner a i x
  have right := cases_for owner b j y
  unfold eligible at x y
  omega

theorem only_local_zero (owner home : Nat)
    (h : eligible owner home 0) : owner = home := by
  unfold eligible at h
  omega

theorem incoming (home : Nat) (h : home < 4) :
    eligible ((home+1)%4) home 1 ∧ eligible ((home+3)%4) home 1 ∧
    tag ((home+1)%4) home 1 = 2 ∧ tag ((home+3)%4) home 1 = 3 := by
  have a : eligible ((home+1)%4) home 1 := by unfold eligible; omega
  have b : eligible ((home+3)%4) home 1 := by unfold eligible; omega
  have left := cases_for _ _ _ a
  have right := cases_for _ _ _ b
  exact ⟨a, b, by omega, by omega⟩

theorem recorded (owner home w millis : Nat)
    (x : eligible owner home w) :
    (millis * 65536 + tag owner home w + 1) % 65536 = tag owner home w + 1 := by
  have bound := cases_for owner home w x
  omega

end TwoNeighbors
